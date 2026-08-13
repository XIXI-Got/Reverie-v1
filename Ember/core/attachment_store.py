# ============================================================
# Chat attachment storage (local files under buckets_dir)
# ============================================================

from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

MAX_ATTACHMENT_BYTES = 50 * 1024 * 1024  # 50 MB
ALLOWED_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp",
    ".pdf", ".txt", ".md", ".json", ".csv",
}

TEXT_INJECT_EXTS = {".txt", ".md", ".json", ".csv"}
# Injected into the LLM prompt; leftover is noted as truncated.
MAX_INJECT_CHARS = 120_000

_MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".json": "application/json",
    ".csv": "text/csv",
}


def _attachments_root(buckets_dir: str) -> str:
    return os.path.join(buckets_dir, "chat_attachments")


def _meta_path(buckets_dir: str) -> str:
    return os.path.join(_attachments_root(buckets_dir), "_index.json")


def _safe_filename(name: str) -> str:
    base = os.path.basename(name or "file")
    base = re.sub(r"[^\w.\-()\u4e00-\u9fff]", "_", base)
    return base[:120] or "file"


def _load_index(buckets_dir: str) -> dict[str, Any]:
    path = _meta_path(buckets_dir)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _save_index(buckets_dir: str, index: dict[str, Any]) -> None:
    root = _attachments_root(buckets_dir)
    os.makedirs(root, exist_ok=True)
    with open(_meta_path(buckets_dir), "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=2)


def store_attachment(
    buckets_dir: str,
    conversation_id: str,
    filename: str,
    raw: bytes,
    mime_type: str | None = None,
) -> dict[str, Any]:
    if len(raw) > MAX_ATTACHMENT_BYTES:
        raise ValueError(f"文件超过 {MAX_ATTACHMENT_BYTES // (1024 * 1024)}MB 限制")
    ext = Path(_safe_filename(filename)).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"不支持的文件类型: {ext or '(无扩展名)'}")

    attach_id = uuid.uuid4().hex[:16]
    conv_dir = os.path.join(_attachments_root(buckets_dir), conversation_id)
    os.makedirs(conv_dir, exist_ok=True)
    stored_name = f"{attach_id}_{_safe_filename(filename)}"
    file_path = os.path.join(conv_dir, stored_name)
    with open(file_path, "wb") as f:
        f.write(raw)

    meta = {
        "id": attach_id,
        "conversation_id": conversation_id,
        "filename": _safe_filename(filename),
        "stored_name": stored_name,
        "mime_type": mime_type or _MIME_BY_EXT.get(ext, "application/octet-stream"),
        "size": len(raw),
        "url": f"/api/attachments/{attach_id}",
    }
    index = _load_index(buckets_dir)
    index[attach_id] = {**meta, "path": file_path}
    _save_index(buckets_dir, index)
    return meta


def get_attachment_meta(buckets_dir: str, attach_id: str) -> dict[str, Any] | None:
    return _load_index(buckets_dir).get(attach_id)


def resolve_attachment_path(buckets_dir: str, attach_id: str) -> tuple[dict[str, Any], str] | None:
    meta = get_attachment_meta(buckets_dir, attach_id)
    if not meta:
        return None
    path = meta.get("path") or ""
    if not path or not os.path.isfile(path):
        return None
    return meta, path


def read_text_attachment(path: str, *, max_chars: int = MAX_INJECT_CHARS) -> tuple[str, bool]:
    """Return (text, truncated). Binary/undecodable files yield empty text."""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return "", False
    for enc in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            text = None
    else:
        return "", False
    if len(text) <= max_chars:
        return text, False
    return text[:max_chars], True


def format_attachments_for_llm(
    buckets_dir: str,
    attachments: list[dict] | None,
) -> str:
    """Expand uploaded files into prompt text. Names-only was why the model could not read them."""
    if not attachments:
        return ""
    blocks: list[str] = []
    for meta in attachments:
        aid = str(meta.get("id") or "").strip()
        name = str(meta.get("filename") or aid or "file")
        mime = str(meta.get("mime_type") or "")
        resolved = resolve_attachment_path(buckets_dir, aid) if aid else None
        if not resolved:
            blocks.append(f"[附件 {name}：文件已丢失，无法读取]")
            continue
        _meta, path = resolved
        ext = Path(name).suffix.lower()
        if ext in TEXT_INJECT_EXTS or mime.startswith("text/") or mime in (
            "application/json", "text/markdown", "text/csv",
        ):
            body, truncated = read_text_attachment(path)
            note = f"\n…[附件过长，已截断至 {MAX_INJECT_CHARS} 字]" if truncated else ""
            blocks.append(f"[附件 {name}]\n{body}{note}")
        else:
            size = meta.get("size") or 0
            blocks.append(
                f"[附件 {name}（{mime or ext or 'binary'}，{size} bytes）已上传；"
                f"当前仅文本类附件会进入模型上下文]"
            )
    return "\n\n".join(blocks)
