from __future__ import annotations

import asyncio
import base64
import csv
import io
import logging
import os
import re
import shutil
import subprocess
import uuid
import wave
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from app.channels.wechat_ilink.cdn_crypto import (
    aes_ecb_padded_size,
    build_cdn_download_url,
    decrypt_aes_ecb_pkcs7,
    encrypt_aes_ecb_pkcs7,
    generate_aes_key,
    md5_hex,
    parse_aes_key,
    stream_decrypt_to_file,
)
from app.channels.wechat_ilink.client import WeChatILinkClient
from app.core.config import MediaConfig
from app.core.security import SecurityManager
from app.core.ssrf_guard import SSRFBlockedError, safe_http_request
from app.extensions.contract import ExtractedLink, MediaItem, OutgoingLink, OutgoingMedia

logger = logging.getLogger(__name__)

URL_REGEX = re.compile(r"https?://[^\s<>\"'\]）)，。；！？]+")
TITLE_REGEX = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
HTML_TAG_REGEX = re.compile(r"<[^>]+>")

try:
    import pilk  # type: ignore[import-not-found]
except ImportError:
    pilk = None


@dataclass
class ParsedInboundContent:
    raw_text: str = ""
    quoted_text: str = ""
    links: list[ExtractedLink] = field(default_factory=list)
    media_items: list[MediaItem] = field(default_factory=list)
    unsupported_card_notice: bool = False


def extract_urls(text: str) -> list[str]:
    if not text:
        return []
    seen: set[str] = set()
    urls: list[str] = []
    for match in URL_REGEX.findall(text):
        cleaned = match.rstrip(".,;:!?)'\"")
        if cleaned not in seen:
            seen.add(cleaned)
            urls.append(cleaned)
    return urls


def detect_image_mime(data: bytes) -> tuple[str, str]:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ".jpg"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return "image/gif", ".gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    return "image/jpeg", ".jpg"


def split_text_chunks(text: str, max_len: int = 1800) -> list[str]:
    """Split long text cleanly along paragraph/newline boundaries."""
    if not text:
        return []
    if len(text) <= max_len:
        return [text]

    chunks: list[str] = []
    remaining = text
    while len(remaining) > max_len:
        window = remaining[:max_len]
        split_at = window.rfind("\n\n")
        if split_at < max_len // 3:
            split_at = window.rfind("\n")
        if split_at < max_len // 3:
            split_at = max_len
        chunks.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip("\n")
    if remaining:
        chunks.append(remaining)
    return chunks


def format_outgoing_text_with_links(text: str, links: list[OutgoingLink]) -> str:
    parts: list[str] = []
    if text:
        parts.append(text.strip())
    if links:
        link_lines = ["相关链接："]
        for link in links:
            if link.title:
                link_lines.append(f"- {link.title}: {link.url}")
            else:
                link_lines.append(f"- {link.url}")
        parts.append("\n".join(link_lines))
    return "\n\n".join(parts)


def check_zip_bomb(file_path: Path, max_uncompressed_bytes: int) -> None:
    if not zipfile.is_zipfile(file_path):
        return
    with zipfile.ZipFile(file_path, "r") as zf:
        total = sum(info.file_size for info in zf.infolist())
        if total > max_uncompressed_bytes:
            raise ValueError(
                f"Archive uncompressed size ({total} bytes) exceeds zip-bomb guard ({max_uncompressed_bytes} bytes)"
            )


def _rows_to_markdown(rows: list[list[Any]], max_rows: int = 200) -> str:
    if not rows:
        return ""
    cleaned_rows = [[str(c if c is not None else "").replace("\n", " ").replace("|", "\\|").strip() for c in row] for row in rows[:max_rows]]
    width = max(len(r) for r in cleaned_rows)
    if width == 0:
        return ""
    normalized = [r + [""] * (width - len(r)) for r in cleaned_rows]
    header = "| " + " | ".join(normalized[0]) + " |"
    sep = "| " + " | ".join(["---"] * width) + " |"
    body = ["| " + " | ".join(r) + " |" for r in normalized[1:]]
    suffix = f"\n\n...（共 {len(rows)} 行，已截断至前 {max_rows} 行）" if len(rows) > max_rows else ""
    return "\n".join([header, sep, *body]) + suffix


def extract_document_text(
    file_path: Path,
    filename: str,
    max_extracted_chars: int = 20_000,
    max_zip_uncompressed_bytes: int = 104_857_600,
) -> str:
    """Extract text/Markdown tables from .docx, .doc, .xlsx, .xls, and .csv files."""
    ext = Path(filename or file_path.name).suffix.lower()

    if ext == ".docx":
        check_zip_bomb(file_path, max_zip_uncompressed_bytes)
        from docx import Document

        doc = Document(str(file_path))
        parts: list[str] = []
        for p in doc.paragraphs:
            t = p.text.strip()
            if t:
                parts.append(t)
        for idx, table in enumerate(doc.tables, start=1):
            rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
            md = _rows_to_markdown(rows)
            if md:
                parts.append(f"\n[表格 {idx}]\n{md}")
        return "\n".join(parts)[:max_extracted_chars]

    if ext == ".doc":
        antiword_bin = shutil.which("antiword")
        if not antiword_bin:
            return "[系统提示：收到旧版 .doc 文件，但当前运行环境未安装 antiword，已保留原始附件供下游处理。]"
        try:
            proc = subprocess.run(
                [antiword_bin, "-m", "UTF-8.txt", str(file_path)],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0:
                return proc.stdout.strip()[:max_extracted_chars]
            logger.warning("antiword exited with %s: %s", proc.returncode, proc.stderr[:200])
            return "[系统提示：.doc 文件解析失败，已保留原始附件。]"
        except subprocess.TimeoutExpired:
            return "[系统提示：.doc 文件解析超时，已保留原始附件。]"

    if ext == ".xlsx":
        check_zip_bomb(file_path, max_zip_uncompressed_bytes)
        import openpyxl

        wb = openpyxl.load_workbook(str(file_path), read_only=True, data_only=True)
        try:
            parts = []
            for sheet_name in wb.sheetnames[:10]:
                ws = wb[sheet_name]
                rows = [list(r) for r in ws.iter_rows(values_only=True)]
                if any(any(c is not None and str(c).strip() for c in r) for r in rows):
                    parts.append(f"## 工作表: {sheet_name}\n{_rows_to_markdown(rows)}")
            return "\n\n".join(parts)[:max_extracted_chars]
        finally:
            wb.close()

    if ext == ".xls":
        import xlrd

        wb = xlrd.open_workbook(str(file_path))
        parts = []
        for sheet in wb.sheets()[:10]:
            rows = [sheet.row_values(r) for r in range(min(sheet.nrows, 200))]
            if rows:
                parts.append(f"## 工作表: {sheet.name}\n{_rows_to_markdown(rows)}")
        return "\n\n".join(parts)[:max_extracted_chars]

    if ext == ".csv":
        raw = file_path.read_bytes()
        text = None
        for enc in ("utf-8-sig", "utf-8", "gb18030"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            return "[系统提示：CSV 编码无法识别，已保留原始附件。]"
        rows = list(csv.reader(io.StringIO(text)))
        return _rows_to_markdown(rows)[:max_extracted_chars]

    return ""


def decode_silk_to_wav(silk_path: Path, wav_path: Path, sample_rate: int = 24000) -> bool:
    """Convert WeChat SILK audio to standard WAV using pilk if installed."""
    if pilk is None:
        return False
    pcm_path = silk_path.with_suffix(".pcm")
    try:
        pilk.decode(str(silk_path), str(pcm_path), pcm_rate=sample_rate)
        pcm_data = pcm_path.read_bytes()
        with wave.open(str(wav_path), "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(sample_rate)
            wav_file.writeframes(pcm_data)
        return True
    except Exception as exc:
        logger.warning("Failed to decode SILK voice %s: %s", silk_path, exc)
        return False
    finally:
        pcm_path.unlink(missing_ok=True)


def _guess_mime_from_ext(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    return {
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".doc": "application/msword",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xls": "application/vnd.ms-excel",
        ".csv": "text/csv",
        ".pdf": "application/pdf",
        ".mp4": "video/mp4",
        ".wav": "audio/wav",
        ".mp3": "audio/mpeg",
        ".silk": "audio/silk",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }.get(ext, "application/octet-stream")


def _safe_ext(filename: str, default_ext: str = ".bin") -> str:
    ext = Path(filename).suffix.lower()
    if ext and re.fullmatch(r"\.[a-z0-9]{1,8}", ext):
        return ext
    return default_ext


class WeChatMediaProcessor:
    """Handles inbound 7-modality decoding and outbound encrypted upload for WeChat iLink."""

    def __init__(
        self,
        *,
        http_client: httpx.AsyncClient,
        outbound_client: httpx.AsyncClient,
        ilink_client: WeChatILinkClient,
        security: SecurityManager,
        media_cfg: MediaConfig,
        media_tmp_dir: str | Path,
        public_base_url: str,
        cdn_base_url: str,
        media_ttl_seconds: int = 3600,
        fetch_link_preview: bool = False,
        allowed_internal_hosts: set[str] | None = None,
    ):
        self._http = http_client
        self._outbound = outbound_client
        self._ilink = ilink_client
        self._security = security
        self._cfg = media_cfg
        self._tmp_dir = Path(media_tmp_dir)
        self._tmp_dir.mkdir(parents=True, exist_ok=True)
        self._public_base_url = public_base_url.rstrip("/")
        self._cdn_base_url = cdn_base_url.rstrip("/")
        self._media_ttl = media_ttl_seconds
        self._fetch_link_preview = fetch_link_preview
        self._allowed_internal = allowed_internal_hosts or set()

    def _signed_url(self, stored_filename: str) -> str:
        token = self._security.sign_media_token(stored_filename, ttl_seconds=self._media_ttl)
        return f"{self._public_base_url}/api/media/{token}"

    async def _download_and_decrypt_to_file(
        self,
        media_obj: dict[str, Any],
        aes_key_b64: str,
        ext: str,
        max_bytes: int,
    ) -> Path:
        key = parse_aes_key(aes_key_b64)
        url = build_cdn_download_url(media_obj, self._cdn_base_url)
        stored_name = f"{uuid.uuid4().hex}{ext}"
        dest = self._tmp_dir / stored_name

        async with self._http.stream("GET", url, timeout=60.0) as resp:
            resp.raise_for_status()
            await stream_decrypt_to_file(
                resp.aiter_bytes(chunk_size=65536),
                key,
                dest,
                max_bytes=max_bytes,
            )
        return dest

    async def _fetch_link_info(self, url: str) -> ExtractedLink:
        if not self._fetch_link_preview:
            return ExtractedLink(url=url)
        try:
            resp = await safe_http_request(
                self._outbound,
                "GET",
                url,
                allowed_internal_hosts=self._allowed_internal,
                timeout=8.0,
                headers={"User-Agent": "WeClawGateway/0.2"},
            )
            ctype = resp.headers.get("content-type", "")
            if resp.status_code != 200 or "html" not in ctype.lower():
                return ExtractedLink(url=url)
            html = resp.text[:65536]
            title_match = TITLE_REGEX.search(html)
            title = HTML_TAG_REGEX.sub("", title_match.group(1)).strip()[:120] if title_match else ""
            body_text = re.sub(r"\s+", " ", HTML_TAG_REGEX.sub(" ", html)).strip()[:400]
            return ExtractedLink(url=url, title=title, snippet=body_text)
        except (SSRFBlockedError, httpx.HTTPError) as exc:
            logger.debug("Link preview skipped for %s: %s", url, exc)
            return ExtractedLink(url=url)

    async def parse_inbound_message(self, msg: dict[str, Any]) -> ParsedInboundContent:
        """Parse WeChat iLink msg.item_list across all 7 supported modalities."""
        result = ParsedInboundContent()
        text_parts: list[str] = []
        quote_parts: list[str] = []
        item_list = msg.get("item_list") or []

        for item in item_list:
            item_type = item.get("type")

            # Optional quoted message context
            ref_msg = item.get("ref_msg")
            if isinstance(ref_msg, dict):
                ref_title = str(ref_msg.get("title") or "").strip()
                if ref_title:
                    quote_parts.append(ref_title)
                ref_item = ref_msg.get("message_item")
                if isinstance(ref_item, dict):
                    ref_text = str((ref_item.get("text_item") or {}).get("text") or "").strip()
                    if ref_text:
                        quote_parts.append(ref_text)

            if item_type == 1:  # TEXT
                txt = str((item.get("text_item") or {}).get("text") or "")
                if txt:
                    text_parts.append(txt)

            elif item_type == 2:  # IMAGE
                image_item = item.get("image_item") or {}
                media_obj = image_item.get("media") or {}
                aes_key_b64 = str(image_item.get("aeskey") or media_obj.get("aes_key") or "")
                try:
                    path = await self._download_and_decrypt_to_file(
                        media_obj, aes_key_b64, ".img", self._cfg.max_image_bytes
                    )
                    head = path.read_bytes()[:16]
                    mime, real_ext = detect_image_mime(head)
                    final_path = path.with_suffix(real_ext)
                    path.rename(final_path)
                    result.media_items.append(
                        MediaItem(
                            media_type="image",
                            local_path=final_path,
                            signed_url=self._signed_url(final_path.name),
                            mime_type=mime,
                            filename=final_path.name,
                            meta={"width": image_item.get("width"), "height": image_item.get("height")},
                        )
                    )
                except Exception as exc:
                    logger.warning("Failed to decrypt inbound image: %s", exc)
                    result.media_items.append(
                        MediaItem(
                            media_type="image",
                            extracted_text=f"[图片下载或解密失败: {exc}]",
                        )
                    )

            elif item_type == 3:  # VOICE
                voice_item = item.get("voice_item") or {}
                asr_text = str(voice_item.get("text") or "").strip()
                media_obj = voice_item.get("media") or {}
                aes_key_b64 = str(media_obj.get("aes_key") or voice_item.get("aeskey") or "")
                local_path: Path | None = None
                mime = "audio/silk"
                signed_url = ""
                if (media_obj.get("full_url") or media_obj.get("encrypt_query_param")) and aes_key_b64:
                    try:
                        silk_path = await self._download_and_decrypt_to_file(
                            media_obj, aes_key_b64, ".silk", self._cfg.max_voice_bytes
                        )
                        wav_path = silk_path.with_suffix(".wav")
                        sample_rate = int(voice_item.get("sample_rate") or 24000)
                        converted = await asyncio.to_thread(decode_silk_to_wav, silk_path, wav_path, sample_rate)
                        if converted:
                            silk_path.unlink(missing_ok=True)
                            local_path = wav_path
                            mime = "audio/wav"
                        else:
                            local_path = silk_path
                        signed_url = self._signed_url(local_path.name)
                    except Exception as exc:
                        logger.warning("Failed to download/decode inbound voice: %s", exc)

                result.media_items.append(
                    MediaItem(
                        media_type="voice",
                        local_path=local_path,
                        signed_url=signed_url,
                        mime_type=mime,
                        filename=local_path.name if local_path else "",
                        extracted_text=asr_text,
                        meta={
                            "playtime": voice_item.get("playtime"),
                            "encode_type": voice_item.get("encode_type"),
                        },
                    )
                )

            elif item_type == 4:  # FILE (.docx, .doc, .xlsx, .xls, .csv, etc.)
                file_item = item.get("file_item") or {}
                orig_name = str(file_item.get("file_name") or "attachment.bin")
                media_obj = file_item.get("media") or {}
                aes_key_b64 = str(media_obj.get("aes_key") or file_item.get("aeskey") or "")
                try:
                    ext = _safe_ext(orig_name, ".bin")
                    local_path = await self._download_and_decrypt_to_file(
                        media_obj, aes_key_b64, ext, self._cfg.max_file_bytes
                    )
                    extracted = await asyncio.to_thread(
                        extract_document_text,
                        local_path,
                        orig_name,
                        self._cfg.max_extracted_chars,
                        self._cfg.max_zip_uncompressed_bytes,
                    )
                    result.media_items.append(
                        MediaItem(
                            media_type="file",
                            local_path=local_path,
                            signed_url=self._signed_url(local_path.name),
                            mime_type=_guess_mime_from_ext(orig_name),
                            filename=orig_name,
                            extracted_text=extracted,
                            meta={"len": file_item.get("len")},
                        )
                    )
                except Exception as exc:
                    logger.warning("Failed to process inbound file %s: %s", orig_name, exc)
                    result.media_items.append(
                        MediaItem(
                            media_type="file",
                            filename=orig_name,
                            extracted_text=f"[文件 {orig_name} 下载或解析失败: {exc}]",
                        )
                    )

            elif item_type == 5:  # VIDEO
                video_item = item.get("video_item") or {}
                media_obj = video_item.get("media") or {}
                thumb_obj = video_item.get("thumb_media") or {}
                aes_key_b64 = str(media_obj.get("aes_key") or video_item.get("aeskey") or "")
                video_path: Path | None = None
                thumb_path: Path | None = None
                signed_url = ""
                try:
                    video_path = await self._download_and_decrypt_to_file(
                        media_obj, aes_key_b64, ".mp4", self._cfg.max_video_bytes
                    )
                    signed_url = self._signed_url(video_path.name)
                except Exception as exc:
                    logger.warning("Failed to decrypt inbound video: %s", exc)

                thumb_key = str(thumb_obj.get("aes_key") or "")
                if (thumb_obj.get("full_url") or thumb_obj.get("encrypt_query_param")) and thumb_key:
                    try:
                        thumb_path = await self._download_and_decrypt_to_file(
                            thumb_obj, thumb_key, ".jpg", self._cfg.max_image_bytes
                        )
                    except Exception as exc:
                        logger.debug("Failed to decrypt video thumbnail: %s", exc)

                result.media_items.append(
                    MediaItem(
                        media_type="video",
                        local_path=video_path,
                        thumb_path=thumb_path,
                        signed_url=signed_url,
                        mime_type="video/mp4",
                        filename=video_path.name if video_path else "video.mp4",
                        extracted_text="" if video_path else "[视频下载或解密失败]",
                        meta={
                            "video_size": video_item.get("video_size"),
                            "play_length": video_item.get("play_length"),
                            "thumb_width": video_item.get("thumb_width"),
                            "thumb_height": video_item.get("thumb_height"),
                        },
                    )
                )

            else:
                # Unknown rich card / forwarded appmsg card not exposed by iLink
                result.unsupported_card_notice = True

        result.raw_text = "\n".join(text_parts).strip()
        result.quoted_text = "\n".join(quote_parts).strip()

        # Extract hyperlinks from text and quoted context
        all_urls = extract_urls(f"{result.raw_text}\n{result.quoted_text}")
        if all_urls:
            result.links = list(await asyncio.gather(*(self._fetch_link_info(u) for u in all_urls)))

        return result

    async def _upload_encrypted_media(
        self,
        *,
        base_url: str,
        bot_token: str,
        to_user_id: str,
        raw_bytes: bytes,
        upload_media_type: int,
        filename: str,
    ) -> tuple[dict[str, Any], int]:
        """Encrypt bytes with AES-128-ECB, request upload URL, POST ciphertext, return (media_ref, ciphertext_len)."""
        aes_key, aes_key_b64, aes_key_hex = generate_aes_key()
        ciphertext = encrypt_aes_ecb_pkcs7(raw_bytes, aes_key)
        filekey = os.urandom(16).hex()

        upload_meta = await self._ilink.get_upload_url(
            base_url=base_url,
            bot_token=bot_token,
            filekey=filekey,
            media_type=upload_media_type,
            to_user_id=to_user_id,
            rawsize=len(raw_bytes),
            rawfilemd5=md5_hex(raw_bytes),
            filesize=aes_ecb_padded_size(len(raw_bytes)),
            aeskey_hex=aes_key_hex,
        )

        upload_full_url = str(upload_meta.get("upload_full_url") or "").strip()
        upload_param = str(upload_meta.get("upload_param") or "").strip()
        if not upload_full_url:
            if not upload_param:
                raise RuntimeError(f"getuploadurl response missing upload_param for {filename}")
            upload_full_url = (
                f"{self._cdn_base_url}/upload"
                f"?encrypted_query_param={quote(upload_param, safe='')}"
                f"&filekey={quote(filekey, safe='')}"
            )

        resp = await self._http.post(
            upload_full_url,
            content=ciphertext,
            headers={"Content-Type": "application/octet-stream"},
            timeout=60.0,
        )
        resp.raise_for_status()
        encrypted_param = resp.headers.get("x-encrypted-param") or ""
        if not encrypted_param:
            raise RuntimeError(f"CDN upload missing x-encrypted-param header for {filename}")

        media_ref = {
            "encrypt_query_param": encrypted_param,
            "aes_key": base64.b64encode(aes_key_hex.encode("ascii")).decode("ascii"),
            "encrypt_type": 1,
        }
        return media_ref, len(ciphertext)

    async def build_outbound_media_item(
        self,
        *,
        base_url: str,
        bot_token: str,
        to_user_id: str,
        media: OutgoingMedia,
    ) -> dict[str, Any]:
        """Build an iLink sendmessage item_list entry.

        Note: Outbound 'voice' automatically falls back to file attachment (type=4)
        because WeChat iLink rejects raw SILK voice pushes with ret=-1.
        """
        effective_type = media.media_type
        if effective_type == "voice":
            effective_type = "file"

        if effective_type == "image":
            media_ref, ct_len = await self._upload_encrypted_media(
                base_url=base_url,
                bot_token=bot_token,
                to_user_id=to_user_id,
                raw_bytes=media.content_bytes,
                upload_media_type=1,
                filename=media.filename,
            )
            return {
                "type": 2,
                "image_item": {
                    "media": media_ref,
                    "mid_size": ct_len,
                },
            }

        if effective_type == "video":
            media_ref, ct_len = await self._upload_encrypted_media(
                base_url=base_url,
                bot_token=bot_token,
                to_user_id=to_user_id,
                raw_bytes=media.content_bytes,
                upload_media_type=2,
                filename=media.filename,
            )
            video_item: dict[str, Any] = {
                "media": media_ref,
                "video_size": ct_len,
            }
            if media.thumb_bytes:
                thumb_ref, _ = await self._upload_encrypted_media(
                    base_url=base_url,
                    bot_token=bot_token,
                    to_user_id=to_user_id,
                    raw_bytes=media.thumb_bytes,
                    upload_media_type=1,
                    filename="thumb.jpg",
                )
                video_item["thumb_media"] = thumb_ref
            return {"type": 5, "video_item": video_item}

        # file (including .docx, .xlsx, .pdf, and voice fallback audio files)
        media_ref, _ = await self._upload_encrypted_media(
            base_url=base_url,
            bot_token=bot_token,
            to_user_id=to_user_id,
            raw_bytes=media.content_bytes,
            upload_media_type=3,
            filename=media.filename,
        )
        return {
            "type": 4,
            "file_item": {
                "media": media_ref,
                "file_name": media.filename,
                "len": str(len(media.content_bytes)),
            },
        }
