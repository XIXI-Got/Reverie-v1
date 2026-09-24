# Parse model-emitted tool markup (DeepSeek DSML / invoke XML) into tool calls.
from __future__ import annotations

import json
import re

_INVOKE_RE = re.compile(
    r'invoke\s+name=["\']([^"\']+)["\']\s*>(.*?)(?:</[^<>]*invoke>|$)',
    re.I | re.S,
)
_PARAM_RE = re.compile(
    r'parameter\s+name=["\']([^"\']+)["\'][^>]*>(.*?)</[^<>]*parameter>',
    re.I | re.S,
)
_FUNC_RE = re.compile(
    r'<function\s*=\s*([^>\s]+)>(.*?)</function>',
    re.I | re.S,
)
_FUNC_PARAM_RE = re.compile(
    r'<parameter\s*=\s*([^>\s]+)>(.*?)</parameter>',
    re.I | re.S,
)


def looks_like_tool_markup(text: str | None) -> bool:
    raw = text or ""
    if not raw.strip():
        return False
    lowered = raw.lower()
    # Require tool-shaped tags — bare "tool_calls" in prose is not enough.
    return (
        "invoke name=" in lowered
        or "<tool_call" in lowered
        or "<tool_calls" in lowered
        or "</tool_calls" in lowered
        or "<function=" in lowered
    )


def parse_tool_markup(text: str | None) -> list[dict]:
    """Return [{name, arguments}, ...] from DSML/XML tool dumps."""
    raw = text or ""
    if not raw.strip():
        return []
    out: list[dict] = []
    for m in _INVOKE_RE.finditer(raw):
        name = (m.group(1) or "").strip()
        body = m.group(2) or ""
        args: dict = {}
        for p in _PARAM_RE.finditer(body):
            args[p.group(1).strip()] = _clean_param(p.group(2))
        if name:
            out.append({"name": name, "arguments": args})
    if out:
        return out
    for m in _FUNC_RE.finditer(raw):
        name = (m.group(1) or "").strip()
        body = m.group(2) or ""
        args = {}
        for p in _FUNC_PARAM_RE.finditer(body):
            args[p.group(1).strip()] = _clean_param(p.group(2))
        if name:
            out.append({"name": name, "arguments": args})
    return out


def strip_tool_markup(text: str | None) -> str:
    raw = text or ""
    if not looks_like_tool_markup(raw):
        return raw
    out = re.sub(r'<[^>]{0,24}DSML[^>]*>', ' ', raw, flags=re.I)
    out = re.sub(r'</?invoke\b[^>]*>', ' ', out, flags=re.I)
    out = re.sub(r'</?parameter\b[^>]*>', ' ', out, flags=re.I)
    out = re.sub(r'</?tool_calls\b[^>]*>', ' ', out, flags=re.I)
    out = re.sub(r'</?tool_call\b[^>]*>', ' ', out, flags=re.I)
    out = re.sub(r'</?function\b[^>]*>', ' ', out, flags=re.I)
    out = re.sub(r'[ \t]+', ' ', out)
    out = re.sub(r'\n{3,}', '\n\n', out)
    return out.strip()


def _clean_param(value: str) -> str:
    s = (value or "").strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        s = s[1:-1]
    try:
        parsed = json.loads(s)
        if isinstance(parsed, (str, int, float, bool)):
            return parsed if not isinstance(parsed, str) else parsed
    except (json.JSONDecodeError, TypeError):
        pass
    return s
