# ============================================================
# Per-file version timeline (changelog.jsonl) — not Git snapshot.py
# ============================================================
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from project_store import changelog_path, sanitize_project_id

logger = logging.getLogger("ember.version_log")

# Workspace-ish relative paths ending in known text/source extensions.
_PATH_RE = re.compile(
    r"(?<![\w./\\-])"
    r"(?:\.?/)?(?:[A-Za-z0-9_\u4e00-\u9fff.-]+/)*"
    r"[A-Za-z0-9_\u4e00-\u9fff.-]+\."
    r"(?:txt|md|json|csv|ya?ml|py|tsx?|jsx?|css|html|bat|toml|ini)"
    r"(?![\w./\\-])",
    re.IGNORECASE,
)

_SUMMARY_OLD_CAP = 80_000
_SUMMARY_NEW_CAP = 80_000
_SUMMARY_LINE_CAP = 80


def version_log_cfg(config: dict | None) -> dict[str, Any]:
    raw = (config or {}).get("version_log")
    return raw if isinstance(raw, dict) else {}


def version_log_enabled(config: dict | None) -> bool:
    return bool(version_log_cfg(config).get("enabled", True))


def summary_mode(config: dict | None) -> str:
    mode = str(version_log_cfg(config).get("summary") or "auto").strip().lower()
    if mode in ("auto", "llm", "off"):
        return mode
    return "auto"


def window_sizes(config: dict | None) -> tuple[int, int]:
    cfg = version_log_cfg(config)
    before = max(0, int(cfg.get("window_before", 3)))
    after = max(0, int(cfg.get("window_after", 3)))
    return before, after


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso_from_epoch(ts: float | None) -> str | None:
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat(timespec="seconds")
    except (OSError, OverflowError, ValueError, TypeError):
        return None


def file_times(path: Path) -> tuple[str | None, str | None]:
    """Return (file_created_at, file_modified_at) ISO strings from filesystem."""
    try:
        st = path.stat()
    except OSError:
        return None, None
    created = getattr(st, "st_birthtime", None)
    if created is None:
        # Windows: st_ctime is creation; POSIX: best-effort metadata time.
        created = st.st_ctime
    return _iso_from_epoch(created), _iso_from_epoch(st.st_mtime)


def normalize_rel_path(path: str | None) -> str:
    s = str(path or "").strip().replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s.strip("/")


def light_diff_summary(
    old_text: str | None,
    new_text: str | None,
    *,
    op: str,
) -> str:
    """Cheap one-line change note; never raises, never blocks on LLM."""
    try:
        if op == "mkdir":
            return "创建目录"
        if op == "restore":
            return "从快照恢复文件"
        old = old_text if isinstance(old_text, str) else None
        new = new_text if isinstance(new_text, str) else ""
        if old is None:
            preview = new.strip().replace("\n", " ")[:60]
            if preview:
                return f"新建：'{preview}{'…' if len(new.strip()) > 60 else ''}'"
            return f"新建文件（{len(new)} 字符）"
        if old == new:
            return "内容未变（重写同文）"
        old_lines = old[:_SUMMARY_OLD_CAP].splitlines()
        new_lines = new[:_SUMMARY_NEW_CAP].splitlines()
        import difflib

        diff = list(
            difflib.unified_diff(
                old_lines,
                new_lines,
                lineterm="",
                n=0,
            )
        )
        added = [ln[1:].strip() for ln in diff if ln.startswith("+") and not ln.startswith("+++")]
        removed = [ln[1:].strip() for ln in diff if ln.startswith("-") and not ln.startswith("---")]
        added = [a for a in added if a]
        removed = [r for r in removed if r]
        if len(added) == 1 and not removed:
            snip = added[0][:_SUMMARY_LINE_CAP]
            return f"新增一行：'{snip}{'…' if len(added[0]) > _SUMMARY_LINE_CAP else ''}'"
        if len(removed) == 1 and not added:
            snip = removed[0][:_SUMMARY_LINE_CAP]
            return f"删除一行：'{snip}{'…' if len(removed[0]) > _SUMMARY_LINE_CAP else ''}'"
        if len(added) == 1 and len(removed) == 1:
            snip = added[0][:_SUMMARY_LINE_CAP]
            return f"修改一行：'{snip}{'…' if len(added[0]) > _SUMMARY_LINE_CAP else ''}'"
        return f"修改约 +{len(added)}/−{len(removed)} 行（{len(old)}→{len(new)} 字符）"
    except Exception:
        return ""


def read_changelog(project_id: str, config: dict | None = None) -> list[dict]:
    pid = sanitize_project_id(project_id)
    if not pid:
        return []
    path = changelog_path(pid, config)
    if not os.path.isfile(path):
        return []
    out: list[dict] = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(rec, dict):
                    out.append(rec)
    except OSError as e:
        logger.warning("read changelog failed %s: %s", pid, e)
    return out


def extract_workspace_paths(*texts: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for text in texts:
        if not text:
            continue
        for m in _PATH_RE.finditer(str(text)):
            rel = normalize_rel_path(m.group(0))
            if not rel or rel in seen:
                continue
            seen.add(rel)
            found.append(rel)
    return found


def _entry_ts(rec: dict) -> str:
    return str(rec.get("ts") or rec.get("created_at") or "")


def window_for_path(
    entries: list[dict],
    path: str,
    *,
    around_ts: str | None = None,
    before: int = 3,
    after: int = 3,
) -> list[dict]:
    """Return neighboring changelog rows for one path (not full file dump)."""
    rel = normalize_rel_path(path)
    if not rel:
        return []
    matched = [
        e for e in entries
        if normalize_rel_path(str(e.get("path") or "")) == rel
    ]
    if not matched:
        return []
    matched.sort(key=_entry_ts)
    if around_ts:
        idx = 0
        for i, e in enumerate(matched):
            if _entry_ts(e) <= around_ts:
                idx = i
            else:
                break
    else:
        idx = len(matched) - 1
    lo = max(0, idx - before)
    hi = min(len(matched), idx + after + 1)
    return matched[lo:hi]


def format_version_log_block(
    by_path: dict[str, list[dict]],
) -> str:
    if not by_path:
        return ""
    parts = ["【版本日志】"]
    for path, rows in by_path.items():
        parts.append(f"文件 {path}：")
        for e in rows:
            ts = _entry_ts(e) or "?"
            op = str(e.get("op") or "?")
            snap = e.get("snapshot")
            summary = str(e.get("summary") or "").strip()
            bit = f"- {ts} · {op}"
            if snap:
                bit += f" · snap={snap}"
            if summary:
                bit += f" · {summary}"
            created = e.get("file_created_at")
            modified = e.get("file_modified_at")
            if created or modified:
                bit += f" · created={created or '—'} mtime={modified or '—'}"
            parts.append(bit)
    return "\n".join(parts)


def build_version_log_injection(
    project_id: str,
    config: dict | None,
    *,
    texts: list[str],
    around_ts: str | None = None,
) -> str:
    """On-demand version log when dialogue surfaces workspace file paths."""
    if not version_log_enabled(config):
        return ""
    pid = sanitize_project_id(project_id)
    if not pid:
        return ""
    paths = extract_workspace_paths(*texts)
    if not paths:
        return ""
    entries = read_changelog(pid, config)
    if not entries:
        return ""
    before, after = window_sizes(config)
    by_path: dict[str, list[dict]] = {}
    for p in paths[:6]:
        win = window_for_path(
            entries, p, around_ts=around_ts, before=before, after=after,
        )
        if win:
            by_path[p] = win
    return format_version_log_block(by_path)
