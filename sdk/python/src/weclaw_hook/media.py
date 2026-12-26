from __future__ import annotations

import base64
import logging
from pathlib import Path
from typing import Iterable

import httpx

from weclaw_hook.models import IncomingMedia, OutgoingMedia

logger = logging.getLogger("weclaw_hook.media")

MEDIA_EXT_LIMITS: dict[str, tuple[str, int]] = {
    ".png": ("image", 10_485_760),
    ".jpg": ("image", 10_485_760),
    ".jpeg": ("image", 10_485_760),
    ".webp": ("image", 10_485_760),
    ".gif": ("image", 10_485_760),
    ".mp4": ("video", 52_428_800),
    ".mp3": ("voice", 5_242_880),
    ".wav": ("voice", 5_242_880),
    ".m4a": ("voice", 5_242_880),
    ".docx": ("file", 20_971_520),
    ".doc": ("file", 20_971_520),
    ".xlsx": ("file", 20_971_520),
    ".xls": ("file", 20_971_520),
    ".csv": ("file", 20_971_520),
    ".pdf": ("file", 20_971_520),
}


def image_from_bytes(content: bytes, filename: str = "image.png") -> OutgoingMedia:
    return OutgoingMedia(
        media_type="image",
        filename=filename,
        content_base64=base64.b64encode(content).decode("ascii"),
    )


def image_from_path(path: str | Path, filename: str | None = None) -> OutgoingMedia:
    p = Path(path)
    return image_from_bytes(p.read_bytes(), filename=filename or p.name)


def file_from_bytes(content: bytes, filename: str) -> OutgoingMedia:
    return OutgoingMedia(
        media_type="file",
        filename=filename,
        content_base64=base64.b64encode(content).decode("ascii"),
    )


def file_from_path(path: str | Path, filename: str | None = None) -> OutgoingMedia:
    p = Path(path)
    return file_from_bytes(p.read_bytes(), filename=filename or p.name)


def video_from_path(
    path: str | Path,
    *,
    filename: str | None = None,
    thumb_path: str | Path | None = None,
) -> OutgoingMedia:
    p = Path(path)
    thumb_b64 = base64.b64encode(Path(thumb_path).read_bytes()).decode("ascii") if thumb_path else None
    return OutgoingMedia(
        media_type="video",
        filename=filename or p.name,
        content_base64=base64.b64encode(p.read_bytes()).decode("ascii"),
        thumb_base64=thumb_b64,
    )


def voice_from_path(path: str | Path, filename: str | None = None) -> OutgoingMedia:
    p = Path(path)
    return OutgoingMedia(
        media_type="voice",
        filename=filename or p.name,
        content_base64=base64.b64encode(p.read_bytes()).decode("ascii"),
    )


async def download_media_to_dir(
    media_items: Iterable[IncomingMedia],
    dest_dir: str | Path,
    *,
    media_types: set[str] | None = None,
    timeout: float = 20.0,
) -> list[Path]:
    """Download signed media URLs from a HookRequest into a local directory."""
    target_dir = Path(dest_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []

    async with httpx.AsyncClient(timeout=timeout) as client:
        for idx, item in enumerate(media_items):
            if media_types and item.media_type not in media_types:
                continue
            if not item.signed_url:
                continue
            try:
                resp = await client.get(item.signed_url)
                if resp.status_code != 200:
                    continue
                suffix = Path(item.filename or "attachment.bin").suffix or ".bin"
                dest = target_dir / f"{item.media_type}_{idx}{suffix}"
                dest.write_bytes(resp.content)
                saved.append(dest)
            except Exception as exc:
                logger.warning("Failed to download media %s: %s", item.signed_url, exc)
    return saved


def _is_hidden_relative(path: Path, root: Path) -> bool:
    try:
        rel = path.relative_to(root)
    except ValueError:
        return True
    return any(part.startswith(".") for part in rel.parts)


def collect_output_files(
    root_dir: str | Path,
    *,
    output_dir: str | Path | None = None,
    ignored_paths: Iterable[str | Path] | None = None,
    excluded_dirs: Iterable[str | Path] | None = None,
    max_files: int = 5,
) -> list[OutgoingMedia]:
    """Scan generated media/document files, prioritizing output_dir and skipping hidden/ignored paths."""
    root = Path(root_dir)
    out_dir = Path(output_dir) if output_dir is not None else None
    ignored_resolved = {Path(p).resolve() for p in (ignored_paths or ())}
    excluded_dir_resolved = {Path(d).resolve() for d in (excluded_dirs or ())}

    candidates: list[Path] = []
    if out_dir is not None and out_dir.is_dir():
        for path in sorted(out_dir.rglob("*")):
            if path.is_file() and not _is_hidden_relative(path, out_dir):
                candidates.append(path)

    for path in sorted(root.rglob("*")):
        if path.is_file() and not _is_hidden_relative(path, root):
            candidates.append(path)

    seen: set[Path] = set()
    results: list[OutgoingMedia] = []
    for path in candidates:
        resolved = path.resolve()
        if resolved in seen or resolved in ignored_resolved:
            continue
        if any(ex in resolved.parents for ex in excluded_dir_resolved):
            continue
        spec = MEDIA_EXT_LIMITS.get(path.suffix.lower())
        if spec is None:
            continue
        media_type, max_bytes = spec
        try:
            size = path.stat().st_size
            if size <= 0 or size > max_bytes:
                logger.warning("Skipping %s (size=%d, limit=%d)", path.name, size, max_bytes)
                continue
            raw = path.read_bytes()
        except OSError as exc:
            logger.warning("Failed reading %s: %s", path, exc)
            continue

        seen.add(resolved)
        results.append(
            OutgoingMedia(
                media_type=media_type,  # type: ignore[arg-type]
                filename=path.name,
                content_base64=base64.b64encode(raw).decode("ascii"),
            )
        )
        if len(results) >= max_files:
            break

    return results
