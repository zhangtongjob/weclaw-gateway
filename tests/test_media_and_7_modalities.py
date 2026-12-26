from __future__ import annotations

import base64
import zipfile
from pathlib import Path

import docx
import httpx
import openpyxl
import pytest

from app.channels.wechat_ilink.cdn_crypto import (
    decrypt_aes_ecb_pkcs7,
    encrypt_aes_ecb_pkcs7,
    generate_aes_key,
    parse_aes_key,
    stream_decrypt_to_file,
)
from app.channels.wechat_ilink.media_processor import (
    WeChatMediaProcessor,
    check_zip_bomb,
    extract_document_text,
    extract_urls,
    format_outgoing_text_with_links,
    split_text_chunks,
)
from app.core.config import MediaConfig
from app.core.security import SecurityManager
from app.extensions.contract import OutgoingLink, OutgoingMedia


def test_parse_aes_key_both_formats():
    raw, b64_raw, hex_str = generate_aes_key()
    assert parse_aes_key(b64_raw) == raw

    b64_hex = base64.b64encode(hex_str.encode("ascii")).decode("ascii")
    assert parse_aes_key(b64_hex) == raw

    sample = b"hello wechat encrypted media!" * 5
    ct = encrypt_aes_ecb_pkcs7(sample, raw)
    assert decrypt_aes_ecb_pkcs7(ct, raw) == sample


@pytest.mark.asyncio
async def test_stream_decrypt_video_payload(tmp_path: Path):
    raw, _, _ = generate_aes_key()
    payload = b"\x00\x00\x00\x18ftypmp42" + (b"video-data-" * 1000)
    ct = encrypt_aes_ecb_pkcs7(payload, raw)

    async def chunk_gen():
        for i in range(0, len(ct), 256):
            yield ct[i : i + 256]

    dest = tmp_path / "video.mp4"
    written = await stream_decrypt_to_file(chunk_gen(), raw, dest, max_bytes=len(payload) + 1024)
    assert written == len(payload)
    assert dest.read_bytes() == payload


def test_extract_docx_xlsx_csv_and_zip_bomb_guard(tmp_path: Path):
    # Word .docx
    dpath = tmp_path / "sample.docx"
    d = docx.Document()
    d.add_paragraph("第一段合同说明")
    tbl = d.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "项目"
    tbl.cell(0, 1).text = "金额"
    tbl.cell(1, 0).text = "网关"
    tbl.cell(1, 1).text = "100"
    d.save(str(dpath))
    dtext = extract_document_text(dpath, "sample.docx")
    assert "第一段合同说明" in dtext
    assert "| 项目 | 金额 |" in dtext

    # Excel .xlsx
    xpath = tmp_path / "sales.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "收入"
    ws.append(["月份", "营收"])
    ws.append(["2026-12", 5200])
    wb.save(str(xpath))
    xtext = extract_document_text(xpath, "sales.xlsx")
    assert "工作表: 收入" in xtext
    assert "| 2026-12 | 5200 |" in xtext

    # CSV
    cpath = tmp_path / "data.csv"
    cpath.write_text("姓名,分数\n张三,98\n", encoding="utf-8")
    ctext = extract_document_text(cpath, "data.csv")
    assert "| 张三 | 98 |" in ctext

    # Zip-bomb guard
    zpath = tmp_path / "huge.zip"
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.txt", "A" * 50000)
    with pytest.raises(ValueError, match="zip-bomb"):
        check_zip_bomb(zpath, max_uncompressed_bytes=1024)


def test_links_and_text_chunking():
    text = "请看这个资料 https://example.com/a/b?x=1，以及 https://python.org。"
    assert extract_urls(text) == ["https://example.com/a/b?x=1", "https://python.org"]

    formatted = format_outgoing_text_with_links(
        "已整理参考资料",
        [OutgoingLink(url="https://example.com", title="示例站点")],
    )
    assert "- 示例站点: https://example.com" in formatted

    long_text = "\n\n".join(["段落" + ("内容" * 120) for _ in range(15)])
    chunks = split_text_chunks(long_text, max_len=1800)
    assert len(chunks) > 1
    assert all(len(c) <= 1800 for c in chunks)


@pytest.mark.asyncio
async def test_voice_asr_inbound_and_outbound_file_fallback(tmp_path: Path):
    class MockUploadILink:
        def __init__(self):
            self.last_media_type = None

        async def get_upload_url(self, **kwargs):
            self.last_media_type = kwargs["media_type"]
            return {"upload_full_url": "https://cdn.mock/upload"}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"x-encrypted-param": "enc_param_123"})

    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    mock_ilink = MockUploadILink()
    proc = WeChatMediaProcessor(
        http_client=mock_http,
        outbound_client=mock_http,
        ilink_client=mock_ilink,  # type: ignore[arg-type]
        security=SecurityManager("test-master-key-32-bytes-minimum!", "admin"),
        media_cfg=MediaConfig(),
        media_tmp_dir=tmp_path / "media",
        public_base_url="http://localhost:8000",
        cdn_base_url="https://novac2c.cdn.weixin.qq.com/c2c",
    )

    parsed = await proc.parse_inbound_message(
        {
            "item_list": [
                {"type": 3, "voice_item": {"text": "帮我总结刚才那份表格", "playtime": 4}}
            ]
        }
    )
    assert len(parsed.media_items) == 1
    assert parsed.media_items[0].media_type == "voice"
    assert parsed.media_items[0].extracted_text == "帮我总结刚才那份表格"

    # Outbound voice must automatically fall back to file (type=4, upload media_type=3)
    item = await proc.build_outbound_media_item(
        base_url="https://ilinkai.weixin.qq.com",
        bot_token="tok",
        to_user_id="u@im.wechat",
        media=OutgoingMedia(media_type="voice", content_bytes=b"ID3fake-mp3", filename="reply.mp3"),
    )
    assert item["type"] == 4
    assert mock_ilink.last_media_type == 3
    assert item["file_item"]["file_name"] == "reply.mp3"
    aes_key_field = item["file_item"]["media"]["aes_key"]
    assert len(base64.b64decode(aes_key_field)) == 32
    assert len(parse_aes_key(aes_key_field)) == 16
    await mock_http.aclose()


def test_collect_generated_media_filters_inputs_and_scripts(tmp_path: Path):
    from weclaw_hook import collect_output_files

    input_dir = tmp_path / "inputs"
    output_dir = tmp_path / "outputs"
    input_dir.mkdir()
    output_dir.mkdir()

    (input_dir / "inbound.png").write_bytes(b"\x89PNG\r\n\x1a\ninbound")
    (output_dir / "cat.png").write_bytes(b"\x89PNG\r\n\x1a\ncat")
    (output_dir / "report.xlsx").write_bytes(b"PK\x03\x04excel")
    (output_dir / "helper.py").write_text("print('ignore')", encoding="utf-8")
    (output_dir / ".hidden.png").write_bytes(b"\x89PNG\r\n\x1a\nhidden")
    last_msg = tmp_path / "last_message.txt"
    last_msg.write_text("done", encoding="utf-8")

    collected = collect_output_files(
        tmp_path,
        output_dir=output_dir,
        ignored_paths={last_msg.resolve()},
        excluded_dirs=[input_dir],
    )
    names = [m.filename for m in collected]
    assert names == ["cat.png", "report.xlsx"]
    assert collected[0].media_type == "image"
    assert collected[1].media_type == "file"
    assert base64.b64decode(collected[0].content_base64).startswith(b"\x89PNG\r\n\x1a\ncat")
