from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

from fastapi import HTTPException
from weclaw_hook import (
    HookRequest,
    HookResponse,
    WeClawHookApp,
    collect_output_files,
    download_media_to_dir,
)

logger = logging.getLogger("codex_webhook")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

EXEC_SEMAPHORE = asyncio.Semaphore(int(os.getenv("CODEX_MAX_CONCURRENCY", "4")))
EXEC_TIMEOUT_SECONDS = float(os.getenv("CODEX_TIMEOUT_SECONDS", "600"))
FIXED_COST_CREDITS = int(os.getenv("CODEX_FIXED_COST", "1"))
CODEX_SANDBOX_MODE = os.getenv("CODEX_SANDBOX_MODE", "workspace-write").strip() or "workspace-write"
GATEWAY_INTERNAL_URL = os.getenv("GATEWAY_INTERNAL_URL", "").strip().rstrip("/")


def _rewrite_media_urls(items: list[Any]) -> list[Any]:
    if not GATEWAY_INTERNAL_URL:
        return items
    target = urlparse(GATEWAY_INTERNAL_URL)
    if not target.scheme or not target.netloc:
        return items
    rewritten: list[Any] = []
    for item in items:
        if not item.signed_url:
            rewritten.append(item)
            continue
        parsed = urlparse(item.signed_url)
        if parsed.hostname in {"localhost", "127.0.0.1"}:
            new_url = urlunparse(
                (target.scheme, target.netloc, parsed.path, parsed.params, parsed.query, parsed.fragment)
            )
            rewritten.append(item.model_copy(update={"signed_url": new_url}))
        else:
            rewritten.append(item)
    return rewritten


def resolve_codex_bin() -> str:
    """Resolve codex CLI path from CODEX_BIN env var or system PATH."""
    env_bin = os.getenv("CODEX_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    found = shutil.which("codex")
    if found:
        return found
    return "codex"


def build_prompt(req: HookRequest, output_dir_rel: str = "outputs") -> str:
    parts: list[str] = [
        "你是一个通过微信接入的 AI 助手，请直接、简洁地回答用户的问题，不要使用复杂的 Markdown 表格。",
        (
            f"重要规则：当用户要求生成图片、图表、Word/Excel/PDF 文档、音频或视频时，"
            f"必须将最终生成的文件保存到当前工作目录下的 {output_dir_rel}/ 目录中"
            f"（若外部生图工具或 MCP 将文件保存到了其他路径，请复制或移动到 {output_dir_rel}/ 目录）；"
            f"如需用 Python 生成 .docx 或 .xlsx，请直接调用 {sys.executable}（已预装 python-docx 与 openpyxl，无需 pip install），"
            "尽量在单个脚本内一次完成并简短回复，不要在文本中粘贴 Base64 数据。"
        ),
    ]

    if req.history:
        hist_lines = ["最近对话上下文："]
        for turn in req.history[-6:]:
            role_label = "用户" if turn.role == "user" else "助手"
            content = turn.content.strip()
            if content:
                hist_lines.append(f"{role_label}: {content[:800]}")
        if len(hist_lines) > 1:
            parts.append("\n".join(hist_lines))

    if req.quoted_text.strip():
        parts.append(f"引用消息：\n{req.quoted_text.strip()}")

    if req.links:
        link_lines = ["消息中的链接："]
        for lk in req.links:
            line = f"- {lk.url}"
            if lk.title.strip():
                line += f" ({lk.title.strip()})"
            if lk.snippet.strip():
                line += f": {lk.snippet.strip()[:200]}"
            link_lines.append(line)
        parts.append("\n".join(link_lines))

    for item in req.media_items:
        if item.media_type == "voice" and item.extracted_text.strip():
            parts.append(f"语音转写内容：\n{item.extracted_text.strip()}")
        elif item.media_type == "file":
            label = f"附件 {item.filename}" if item.filename else "附件"
            if item.extracted_text.strip():
                parts.append(f"{label} 提取正文：\n{item.extracted_text.strip()[:8000]}")
            else:
                parts.append(f"收到{label}（无可用提取正文）。")
        elif item.media_type == "video":
            parts.append(f"收到视频附件：{item.filename or 'video.mp4'}")

    if req.query:
        parts.append(f"用户消息：\n{req.query}")
    else:
        parts.append("用户发送了上述附件，请结合内容给出简要分析与回复。")

    return "\n\n".join(parts)


hook = WeClawHookApp(
    secret=os.getenv("CODEX_WEBHOOK_SECRET") or os.getenv("WEBHOOK_SECRET", ""),
    title="WeClaw Local Codex CLI Webhook Demo",
    version="0.2.0",
    default_cost=FIXED_COST_CREDITS,
    health_extra=lambda: {
        "codex_bin": resolve_codex_bin(),
        "timeout_seconds": EXEC_TIMEOUT_SECONDS,
        "sandbox_mode": CODEX_SANDBOX_MODE,
    },
)


@hook.handle("/webhook/codex", cost_credits=FIXED_COST_CREDITS)
async def handle_codex(req: HookRequest) -> HookResponse:
    prompt = build_prompt(req)
    codex_bin = resolve_codex_bin()

    # Prepend venv bin dir and codex bin dir so python/node resolve cleanly inside subprocess
    env = os.environ.copy()
    path_parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    for extra_dir in (str(Path(sys.executable).parent), str(Path(codex_bin).parent)):
        if extra_dir and extra_dir != "." and extra_dir not in path_parts:
            path_parts.insert(0, extra_dir)
    env["PATH"] = os.pathsep.join(path_parts)
    venv_root = Path(sys.executable).parent.parent
    if (venv_root / "pyvenv.cfg").is_file():
        env["VIRTUAL_ENV"] = str(venv_root)

    start = time.monotonic()
    async with EXEC_SEMAPHORE:
        with tempfile.TemporaryDirectory(prefix="weclaw_codex_") as tmp:
            tmpdir = Path(tmp)
            input_dir = tmpdir / "inputs"
            output_dir = tmpdir / "outputs"
            input_dir.mkdir(parents=True, exist_ok=True)
            output_dir.mkdir(parents=True, exist_ok=True)
            out_file = tmpdir / "last_message.txt"

            image_paths = await download_media_to_dir(
                _rewrite_media_urls(req.media_items),
                input_dir,
                media_types={"image"},
            )
            ignored = {out_file.resolve(), *(p.resolve() for p in image_paths)}

            sandbox_args = (
                ["--dangerously-bypass-approvals-and-sandbox"]
                if CODEX_SANDBOX_MODE == "bypass"
                else ["--sandbox", CODEX_SANDBOX_MODE]
            )
            cmd = [
                codex_bin,
                "exec",
                "--skip-git-repo-check",
                *sandbox_args,
                "--ephemeral",
                "--color",
                "never",
                "-C",
                str(tmpdir),
                "-o",
                str(out_file),
            ]
            for img in image_paths:
                cmd.extend(["-i", str(img)])
            cmd.append("-")

            logger.info("Running codex exec for msg=%s user=%s", req.message_id, req.user_id)
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(input=prompt.encode("utf-8")),
                    timeout=EXEC_TIMEOUT_SECONDS,
                )
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                logger.error("codex exec timed out after %.1fs", EXEC_TIMEOUT_SECONDS)
                raise HTTPException(status_code=504, detail="codex exec timed out")

            reply = ""
            if out_file.is_file():
                reply = out_file.read_text(encoding="utf-8", errors="replace").strip()
            if not reply and stdout:
                reply = stdout.decode("utf-8", errors="replace").strip()

            media_list = collect_output_files(
                tmpdir,
                output_dir=output_dir,
                ignored_paths=ignored,
                excluded_dirs=[input_dir],
            )
            if not reply and media_list:
                reply = "已为您生成以下文件。"

            elapsed_ms = int((time.monotonic() - start) * 1000)
            if proc.returncode != 0 and not reply and not media_list:
                err_text = stderr.decode("utf-8", errors="replace").strip()[:500]
                logger.error("codex exec failed rc=%s stderr=%s", proc.returncode, err_text)
                raise HTTPException(status_code=500, detail=f"codex exec failed: {err_text}")

            if not reply and not media_list:
                raise HTTPException(status_code=500, detail="codex exec returned empty output")

            logger.info(
                "codex exec finished msg=%s elapsed=%dms chars=%d media=%d",
                req.message_id,
                elapsed_ms,
                len(reply),
                len(media_list),
            )
            detail: dict[str, Any] = {
                "provider": "local-codex-cli",
                "elapsed_ms": elapsed_ms,
                "media_count": len(media_list),
                "media_files": [m.filename for m in media_list],
            }
            return HookResponse(
                reply_text=reply,
                billable=True,
                cost_credits=FIXED_COST_CREDITS,
                media_list=media_list,
                detail=detail,
            )


app = hook.fastapi
