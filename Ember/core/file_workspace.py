# Sandboxed file tools: list / read / write / mkdir / restore
# Root is the user-specified project directory (fallback: buckets/projects/{id}/workspace/)
from __future__ import annotations

import json
import logging
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from project_store import (
    ProjectStore,
    changelog_path,
    sanitize_project_id,
    snapshots_dir,
)
from version_log import (
    file_times,
    light_diff_summary,
    summary_mode,
    utc_now_iso,
    version_log_enabled,
)

logger = logging.getLogger("ember.workspace")

ALLOWED_EXTS = frozenset({
    ".txt", ".md", ".json", ".csv", ".yaml", ".yml",
    ".py", ".ts", ".tsx", ".js", ".jsx", ".css", ".html",
    ".bat", ".toml", ".ini",
})
MAX_FILE_BYTES = 2_000_000
MAX_WRITE_BYTES = 1_000_000
MAX_LIST_ENTRIES = 400
MAX_READ_CHARS = 200_000

FILE_TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "file_list",
            "description": (
                "列出当前项目沙盒内的文件。path 相对工作区根，默认列出根目录。"
                "仅项目模式可用。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "相对目录，默认 ."},
                    "recursive": {"type": "boolean", "description": "是否递归，默认 false"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "file_read",
            "description": "读取项目工作区内的文本/源码文件。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "相对路径，如 notes.md 或 core/decay_engine.py"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "file_write",
            "description": (
                "写入项目工作区文件。覆盖已有文件前会自动快照，可 file_restore 回滚。"
                "允许 txt/md/json/csv/yaml/py/ts/tsx/js/css 等。"
                "若写入的是记忆卡片 JSON，返回中会提示用 reindex_card 重算向量。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "相对路径"},
                    "content": {"type": "string", "description": "文件全文"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "file_mkdir",
            "description": "在项目沙盒内创建目录。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "相对目录路径"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "file_restore",
            "description": "从最近一次写入快照回滚指定文件。可传 snapshot 目录名。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "相对路径"},
                    "snapshot": {"type": "string", "description": "快照 id，空则用该文件最近一次"},
                },
                "required": ["path"],
            },
        },
    },
]

FILE_TOOL_NAMES = frozenset(t["function"]["name"] for t in FILE_TOOLS)


class FileWorkspaceError(ValueError):
    pass


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")


def _posix_rel(rel: str) -> str:
    raw = (rel or "").strip().replace("\\", "/")
    if not raw or raw in (".", "./"):
        return ""
    if raw.startswith("/") or raw.startswith("~"):
        raise FileWorkspaceError("禁止绝对路径")
    # Windows drive / UNC
    if len(raw) >= 2 and raw[1] == ":":
        raise FileWorkspaceError("禁止绝对路径")
    if raw.startswith("//"):
        raise FileWorkspaceError("禁止绝对路径")
    parts: list[str] = []
    for p in raw.split("/"):
        if p in ("", "."):
            continue
        if p == ".." or p in (".",):
            raise FileWorkspaceError("路径越界")
        if p in (".",) or any(ch in p for ch in ("\x00",)):
            raise FileWorkspaceError("路径无效")
        parts.append(p)
    return "/".join(parts)


def _ext_ok(rel: str) -> bool:
    ext = Path(rel).suffix.lower()
    return ext in ALLOWED_EXTS


_PATH_KEYS = ("path", "file_path", "filepath", "filename", "file", "target", "relpath", "路径")
_CONTENT_KEYS = ("content", "text", "body", "data", "contents", "source", "正文")


def parse_tool_args(raw: str | dict | None) -> dict:
    """Best-effort parse of tool arguments; models often emit truncated or aliased JSON."""
    if isinstance(raw, dict):
        return raw
    blob = (raw or "").strip()
    if not blob:
        return {}

    def _loads(text: str) -> dict | None:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return None
        if isinstance(data, dict):
            return data
        if isinstance(data, str):
            return parse_tool_args(data)
        return None

    hit = _loads(blob)
    if hit is not None:
        return hit

    # Truncated / nearly-JSON: close open strings and braces, then retry.
    fixed = blob
    if fixed.count('"') % 2 == 1:
        fixed += '"'
    # Drop dangling comma before end
    fixed = re.sub(r",\s*$", "", fixed)
    open_curly = fixed.count("{") - fixed.count("}")
    open_square = fixed.count("[") - fixed.count("]")
    if open_square > 0:
        fixed += "]" * open_square
    if open_curly > 0:
        fixed += "}" * open_curly
    hit = _loads(fixed)
    if hit is not None:
        return hit

    out: dict = {}
    m = re.search(
        r'"(?:path|file_path|filepath|filename|file|target|路径)"\s*:\s*"((?:\\.|[^"\\])*)"',
        blob,
    )
    if m:
        out["path"] = m.group(1).replace('\\"', '"').replace("\\\\", "\\")
    else:
        # Truncated path value without closing quote
        m = re.search(
            r'"(?:path|file_path|filepath|filename|file|target|路径)"\s*:\s*"((?:\\.|[^"\\])*)$',
            blob,
        )
        if m:
            out["path"] = m.group(1).replace('\\"', '"').replace("\\\\", "\\")
    m = re.search(
        r'"(?:content|text|body|contents|正文)"\s*:\s*"((?:\\.|[^"\\])*)"',
        blob,
        re.S,
    )
    if m:
        out["content"] = m.group(1).replace('\\"', '"').replace("\\\\", "\\")
    else:
        m = re.search(
            r'"(?:content|text|body|contents|正文)"\s*:\s*"((?:\\.|[^"\\])*)$',
            blob,
            re.S,
        )
        if m:
            out["content"] = m.group(1).replace('\\"', '"').replace("\\\\", "\\")
    return out


def coerce_path_arg(args: dict | None) -> str:
    args = args or {}
    for key in _PATH_KEYS:
        val = args.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return ""


def coerce_content_arg(args: dict | None) -> str:
    args = args or {}
    for key in _CONTENT_KEYS:
        val = args.get(key)
        if val is not None:
            return val if isinstance(val, str) else str(val)
    return ""


def card_reindex_hint(rel_s: str, target: Path | None = None, content: str | None = None) -> str:
    """If the write looks like a memory-card JSON, prompt the agent to reindex."""
    posix = (rel_s or "").replace("\\", "/").lstrip("./")
    looks_card_path = posix.lower().endswith(".json") and (
        "/cards/" in f"/{posix.lower()}"
        or Path(posix).name.lower().startswith("card_")
        or posix.lower().startswith("buckets/cards/")
    )
    data: dict | None = None
    raw = content
    if raw is None and target is not None and target.is_file():
        try:
            raw = target.read_text(encoding="utf-8")
        except OSError:
            raw = None
    if raw:
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            parsed = None
        if isinstance(parsed, dict):
            data = parsed
    if not looks_card_path:
        if not data:
            return ""
        schema = str(data.get("schema_version") or "")
        cid = str(data.get("id") or "")
        if schema != "memory-card-v1" and not cid.startswith("card_"):
            return ""
    cid = ""
    if data:
        cid = str(data.get("id") or "").strip()
    if not cid:
        cid = Path(posix).stem
    if not cid:
        return ""
    return f"\n已写入。如需让检索立即反映新内容，请调用 reindex_card(card_id={cid})"


class FileWorkspace:
    """Constrained filesystem rooted at a single project's workspace/."""

    def __init__(self, project_id: str, config: dict | None = None):
        pid = sanitize_project_id(project_id)
        if not pid:
            raise FileWorkspaceError("无效 project_id")
        self.project_id = pid
        self.config = config or {}
        self.store = ProjectStore(self.config)
        self.store.ensure_dirs(pid)
        self.root = Path(self.store.workspace_root(pid)).resolve()
        self.snap_root = Path(snapshots_dir(pid, self.config)).resolve()
        self.log_path = changelog_path(pid, self.config)
        try:
            from agent_experiment import ensure_experiment_template
            ensure_experiment_template(self.root)
        except Exception:
            logger.debug("experiment template seed skipped", exc_info=True)

    def _resolve(self, rel: str, *, must_exist: bool = False) -> tuple[str, Path]:
        rel_s = _posix_rel(rel)
        target = (self.root / rel_s.replace("/", os.sep)).resolve() if rel_s else self.root
        try:
            target.relative_to(self.root)
        except ValueError as e:
            raise FileWorkspaceError("路径越界") from e
        if self._escapes_via_symlink(target):
            raise FileWorkspaceError("不允许符号链接逃出沙盒")
        if must_exist and not target.exists():
            raise FileWorkspaceError(f"不存在: {rel_s or '.'}")
        return rel_s, target

    def _escapes_via_symlink(self, target: Path) -> bool:
        try:
            if target.is_symlink():
                return True
        except OSError:
            return True
        cur = target
        try:
            while True:
                if cur == self.root:
                    break
                if cur.is_symlink():
                    return True
                parent = cur.parent
                if parent == cur:
                    break
                cur = parent
        except OSError:
            return True
        return False

    def _append_log(self, op: str, **extra: Any) -> None:
        now = utc_now_iso()
        rec = {
            "ts": now,
            "created_at": now,
            "op": op,
            "project_id": self.project_id,
            **extra,
        }
        # Drop None values so jsonl stays tidy; keep empty summary as "".
        clean = {k: v for k, v in rec.items() if v is not None}
        if "summary" not in clean:
            clean["summary"] = ""
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(clean, ensure_ascii=False) + "\n")
        try:
            self.store.touch(self.project_id)
        except Exception:
            pass

    def _maybe_summary(
        self,
        op: str,
        *,
        old_text: str | None = None,
        new_text: str | None = None,
    ) -> str:
        if not version_log_enabled(self.config):
            return ""
        mode = summary_mode(self.config)
        if mode == "off":
            return ""
        # llm = future async; for now same as auto (non-blocking light diff).
        return light_diff_summary(old_text, new_text, op=op)

    def _snapshot_existing(self, rel_s: str, target: Path) -> str:
        if not target.is_file():
            return ""
        stamp = _utc_stamp()
        dest = self.snap_root / stamp / rel_s.replace("/", os.sep)
        n = 0
        while dest.exists():
            n += 1
            stamp = f"{_utc_stamp()}-{n}"
            dest = self.snap_root / stamp / rel_s.replace("/", os.sep)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, dest)
        return stamp

    def list(self, path: str = "", *, recursive: bool = False) -> str:
        rel_s, target = self._resolve(path or "")
        if target.is_file():
            return f"文件 {rel_s} ({target.stat().st_size} bytes)"
        if not target.exists():
            raise FileWorkspaceError(f"目录不存在: {rel_s or '.'}")
        if not target.is_dir():
            raise FileWorkspaceError("不是目录")
        entries: list[str] = []
        if recursive:
            walker = os.walk(target, followlinks=False)
            for dirpath, dirnames, filenames in walker:
                dirnames[:] = [d for d in dirnames if not (Path(dirpath) / d).is_symlink()]
                for name in sorted(dirnames):
                    full = Path(dirpath) / name
                    rel = full.relative_to(self.root).as_posix()
                    entries.append(f"dir  {rel}/")
                    if len(entries) >= MAX_LIST_ENTRIES:
                        break
                if len(entries) >= MAX_LIST_ENTRIES:
                    break
                for name in sorted(filenames):
                    full = Path(dirpath) / name
                    if full.is_symlink():
                        continue
                    rel = full.relative_to(self.root).as_posix()
                    size = full.stat().st_size if full.is_file() else 0
                    entries.append(f"file {rel} ({size})")
                    if len(entries) >= MAX_LIST_ENTRIES:
                        break
        else:
            for child in sorted(target.iterdir(), key=lambda p: p.name.lower()):
                if child.is_symlink():
                    continue
                rel = child.relative_to(self.root).as_posix()
                if child.is_dir():
                    entries.append(f"dir  {rel}/")
                elif child.is_file():
                    entries.append(f"file {rel} ({child.stat().st_size})")
                if len(entries) >= MAX_LIST_ENTRIES:
                    break
        head = f"工作区 {self.project_id}/" + (rel_s or ".")
        if not entries:
            return head + "\n（空）"
        more = ""
        if len(entries) >= MAX_LIST_ENTRIES:
            more = f"\n…已截断，最多 {MAX_LIST_ENTRIES} 条"
        return head + "\n" + "\n".join(entries) + more

    def read(self, path: str) -> str:
        rel_s, target = self._resolve(path, must_exist=True)
        if not rel_s:
            raise FileWorkspaceError("请指定文件路径")
        if not _ext_ok(rel_s):
            raise FileWorkspaceError("不支持的文件类型")
        if not target.is_file() or target.is_symlink():
            raise FileWorkspaceError("不是普通文件")
        size = target.stat().st_size
        if size > MAX_FILE_BYTES:
            raise FileWorkspaceError(f"文件过大（>{MAX_FILE_BYTES} bytes）")
        text = target.read_text(encoding="utf-8")
        if len(text) > MAX_READ_CHARS:
            return text[:MAX_READ_CHARS] + f"\n…已截断（共 {len(text)} 字符）"
        return text

    def write(self, path: str, content: str) -> str:
        rel_s, target = self._resolve(path)
        if not rel_s:
            raise FileWorkspaceError("请指定文件路径")
        if not _ext_ok(rel_s):
            raise FileWorkspaceError("不支持的文件类型")
        data = content if isinstance(content, str) else str(content)
        encoded = data.encode("utf-8")
        if len(encoded) > MAX_WRITE_BYTES:
            raise FileWorkspaceError(f"写入过大（>{MAX_WRITE_BYTES} bytes）")
        snap = ""
        old_text: str | None = None
        created_before: str | None = None
        if target.exists():
            if target.is_symlink() or not target.is_file():
                raise FileWorkspaceError("无法覆盖该路径")
            created_before, _ = file_times(target)
            try:
                old_text = target.read_text(encoding="utf-8")
            except OSError:
                old_text = ""
            snap = self._snapshot_existing(rel_s, target)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.parent.resolve() != self.root:
            try:
                target.parent.resolve().relative_to(self.root)
            except ValueError as e:
                raise FileWorkspaceError("路径越界") from e
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(encoded)
        os.replace(tmp, target)
        created_at, modified_at = file_times(target)
        if created_before:
            created_at = created_before
        summary = self._maybe_summary("write", old_text=old_text, new_text=data)
        self._append_log(
            "write",
            path=rel_s,
            bytes=len(encoded),
            snapshot=snap or None,
            file_created_at=created_at,
            file_modified_at=modified_at,
            summary=summary,
        )
        extra = f"，已快照 {snap}" if snap else "（新建）"
        hint = card_reindex_hint(rel_s, target, data)
        return f"已写入 {rel_s}（{len(encoded)} bytes）{extra}{hint}"

    def mkdir(self, path: str) -> str:
        rel_s, target = self._resolve(path)
        if not rel_s:
            raise FileWorkspaceError("请指定目录路径")
        if target.exists() and not target.is_dir():
            raise FileWorkspaceError("路径已存在且不是目录")
        existed = target.exists()
        target.mkdir(parents=True, exist_ok=True)
        created_at, modified_at = file_times(target)
        summary = "" if existed else self._maybe_summary("mkdir")
        self._append_log(
            "mkdir",
            path=rel_s,
            file_created_at=created_at,
            file_modified_at=modified_at,
            summary=summary,
        )
        return f"已创建目录 {rel_s}/"

    def restore(self, path: str, snapshot: str = "") -> str:
        rel_s, target = self._resolve(path)
        if not rel_s:
            raise FileWorkspaceError("请指定文件路径")
        stamp = (snapshot or "").strip()
        if stamp:
            if "/" in stamp or "\\" in stamp or stamp in (".", ".."):
                raise FileWorkspaceError("无效快照 id")
            src = self.snap_root / stamp / rel_s.replace("/", os.sep)
            src = src.resolve()
            try:
                src.relative_to(self.snap_root)
            except ValueError as e:
                raise FileWorkspaceError("快照路径越界") from e
            if not src.is_file():
                raise FileWorkspaceError(f"快照中没有 {rel_s}")
        else:
            src = self._latest_snapshot_file(rel_s)
            if src is None:
                raise FileWorkspaceError(f"没有 {rel_s} 的快照可回滚")
            stamp = src.relative_to(self.snap_root).parts[0]
        # snapshot current before restore
        pre = ""
        created_before: str | None = None
        old_text: str | None = None
        if target.exists() and target.is_file():
            created_before, _ = file_times(target)
            try:
                old_text = target.read_text(encoding="utf-8")
            except OSError:
                old_text = ""
            pre = self._snapshot_existing(rel_s, target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        created_at, modified_at = file_times(target)
        if created_before:
            created_at = created_before
        new_text = None
        try:
            new_text = target.read_text(encoding="utf-8")
        except OSError:
            new_text = None
        summary = self._maybe_summary("restore", old_text=old_text, new_text=new_text)
        self._append_log(
            "restore",
            path=rel_s,
            snapshot=stamp,
            pre_snapshot=pre or None,
            file_created_at=created_at,
            file_modified_at=modified_at,
            summary=summary or "从快照恢复文件",
        )
        return f"已从快照 {stamp} 回滚 {rel_s}"

    def _latest_snapshot_file(self, rel_s: str) -> Path | None:
        if not self.snap_root.is_dir():
            return None
        found: list[tuple[str, Path]] = []
        for child in self.snap_root.iterdir():
            if not child.is_dir() or child.is_symlink():
                continue
            cand = child / rel_s.replace("/", os.sep)
            if cand.is_file() and not cand.is_symlink():
                try:
                    cand.resolve().relative_to(self.snap_root)
                except ValueError:
                    continue
                found.append((child.name, cand))
        if not found:
            return None
        found.sort(key=lambda x: x[0], reverse=True)
        return found[0][1]

    def execute(self, name: str, args: dict | None = None) -> str:
        args = parse_tool_args(args) if not isinstance(args, dict) else dict(args or {})
        try:
            if name == "file_list":
                return self.list(
                    coerce_path_arg(args),
                    recursive=bool(args.get("recursive", False)),
                )
            if name == "file_read":
                path = coerce_path_arg(args)
                if not path:
                    logger.warning("file_read missing path keys=%s", list(args.keys()))
                    return "文件工具失败: 请指定文件路径（需要 path，例如 core/foo.py）"
                return self.read(path)
            if name == "file_write":
                path = coerce_path_arg(args)
                if not path:
                    keys = ",".join(str(k) for k in args.keys()) or "无"
                    logger.warning("file_write missing path keys=%s", keys)
                    return f"文件工具失败: 请指定文件路径（未收到 path，参数键: {keys}）"
                return self.write(path, coerce_content_arg(args))
            if name == "file_mkdir":
                path = coerce_path_arg(args)
                if not path:
                    return "文件工具失败: 请指定目录路径"
                return self.mkdir(path)
            if name == "file_restore":
                path = coerce_path_arg(args)
                if not path:
                    return "文件工具失败: 请指定文件路径"
                return self.restore(path, str(args.get("snapshot") or ""))
            return f"未知文件工具: {name}"
        except FileWorkspaceError as e:
            return f"文件工具失败: {e}"
        except OSError as e:
            logger.warning("workspace os error %s: %s", name, e)
            return f"文件工具失败: {e}"
