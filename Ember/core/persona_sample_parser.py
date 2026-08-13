# ============================================================
# Module: Persona calibration sample parser (#30)
# Aggressive format detection for paste samples - NOT import path.
# ============================================================

from __future__ import annotations

import re
from typing import Any

_BRACKET_LINE_RE = re.compile(r"^\[(.+?)\]\s*(.*)")
_COLON_LINE_RE = re.compile(
    r"^([^\s:\uFF1A,\uFF0C\u3002\uFF01\uFF1F\uff1b;\uFF08\uFF09()\u3010\u3011\[\]]{1,12})[:\uFF1A]\s*(.*)"
)
_HARD_ROUND_RE = re.compile(r"^===.+$|^---+$")
_NARRATIVE_COLON_HINTS = frozenset({
    "\u4ed6\u8bf4", "\u5979\u8bf4", "\u6ce8", "\u5907\u6ce8", "\u8bf4\u660e",
    "\u4f8b\u5982", "\u6bd4\u5982", "\u6807\u9898", "\u6458\u8981",
})

_ROLE_ALIASES: dict[str, str] = {
    "\u7528\u6237": "user", "human": "user", "user": "user", "\u6211": "user",
    "\u52a9\u624b": "assistant", "ai": "assistant", "assistant": "assistant",
    "q": "user",
}

_PREFIX_QUOTE_RE = re.compile(
    r'^[\s"\u201c\u201d\u2018\u2019\u300c\u300d\u300e\u300f\u3010\u3011\[\(\-\u2014\u2013\u2022*\u00b7]+'
)
_PREFIX_NUM_RE = re.compile(r"^\d+[.)\u3001\uff0e]\s*")
_CORPUS_MIN_SEGMENTS = 6
_CORPUS_MIN_CHARS = 200


def _split_hard_rounds(text: str) -> list[str]:
    chunks = re.split(r"\n(?:===.+|---+)\n", text or "")
    if len(chunks) < 2:
        return [text or ""]
    out = [c.strip() for c in chunks if c and c.strip()]
    return out or [text or ""]


def _bracket_speaker_lines(text: str) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for line in (text or "").splitlines():
        s = line.strip()
        if not s:
            continue
        m = _BRACKET_LINE_RE.match(s)
        if m:
            rows.append((m.group(1).strip(), m.group(2)))
    return rows


def _colon_speaker_lines(text: str) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for line in (text or "").splitlines():
        s = line.strip()
        if not s or _HARD_ROUND_RE.match(s):
            continue
        m = _COLON_LINE_RE.match(s)
        if not m:
            continue
        name = m.group(1).strip()
        if name in _NARRATIVE_COLON_HINTS:
            continue
        rows.append((name, m.group(2)))
    return rows


def _speaker_stats(rows: list[tuple[str, str]]) -> dict[str, dict[str, int]]:
    stats: dict[str, dict[str, int]] = {}
    for name, body in rows:
        key = name.strip()
        if not key:
            continue
        st = stats.setdefault(key, {"turns": 0, "chars": 0})
        st["turns"] += 1
        st["chars"] += len(body)
    return stats


def _alternation_rate(names: list[str]) -> float:
    if len(names) < 2:
        return 0.0
    switches = sum(1 for i in range(1, len(names)) if names[i] != names[i - 1])
    return switches / (len(names) - 1)


def detect_sample_format(text: str) -> dict[str, Any]:
    raw = text or ""
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    warnings: list[str] = []

    bracket_rows = _bracket_speaker_lines(raw)
    bracket_stats = _speaker_stats(bracket_rows)
    if len(bracket_stats) >= 2:
        return {
            "mode": "dialogue",
            "dialect": "bracket",
            "speakers": [
                {"name": k, "turns": v["turns"], "chars": v["chars"]}
                for k, v in sorted(bracket_stats.items(), key=lambda x: -x[1]["turns"])
            ],
            "rounds_estimate": max(1, len(bracket_rows) // 2),
            "segments_estimate": 0,
            "warnings": warnings,
        }

    colon_rows = _colon_speaker_lines(raw)
    colon_stats = _speaker_stats(colon_rows)
    colon_names = [n for n, _ in colon_rows]
    non_empty = len(lines)
    speaker_line_ratio = len(colon_rows) / max(1, non_empty)
    alt_rate = _alternation_rate(colon_names)

    colon_ok = (
        len(colon_stats) >= 2
        and all(v["turns"] >= 2 for v in colon_stats.values())
        and speaker_line_ratio >= 0.5
        and alt_rate >= 0.6
    )
    if colon_ok:
        return {
            "mode": "dialogue",
            "dialect": "colon",
            "speakers": [
                {"name": k, "turns": v["turns"], "chars": v["chars"]}
                for k, v in sorted(colon_stats.items(), key=lambda x: -x[1]["turns"])
            ],
            "rounds_estimate": max(1, len(colon_rows) // 2),
            "segments_estimate": 0,
            "warnings": warnings,
        }

    segments = _parse_corpus_segments(raw, strict=False)
    total_chars = sum(len(s) for s in segments)
    return {
        "mode": "corpus",
        "dialect": None,
        "speakers": [],
        "rounds_estimate": 0,
        "segments_estimate": len(segments),
        "warnings": warnings,
        "corpus_chars": total_chars,
        "corpus_sufficient": len(segments) >= _CORPUS_MIN_SEGMENTS and total_chars >= _CORPUS_MIN_CHARS,
    }


def _alias_role(name: str) -> str | None:
    key = name.strip()
    if not key:
        return None
    lookup = key.lower() if key.isascii() else key
    return _ROLE_ALIASES.get(lookup)


def _map_speakers(
    names_in_order: list[str],
    *,
    persona_speaker: str | None = None,
) -> tuple[dict[str, str], list[str]]:
    warnings: list[str] = []
    unique: list[str] = []
    for n in names_in_order:
        if n not in unique:
            unique.append(n)

    mapping: dict[str, str] = {}
    for n in unique:
        role = _alias_role(n)
        if role:
            mapping[n] = role

    if persona_speaker:
        ps = persona_speaker.strip()
        for n in unique:
            if n == ps or n.lower() == ps.lower():
                mapping[n] = "assistant"
            elif n not in mapping:
                mapping[n] = "user"

    unmapped = [n for n in unique if n not in mapping]
    if len(unmapped) >= 2 and not persona_speaker:
        first, second = unmapped[0], unmapped[1]
        if first not in mapping:
            mapping[first] = "user"
        if second not in mapping:
            mapping[second] = "assistant"
        for n in unmapped[2:]:
            mapping.setdefault(n, "user")
        warnings.append(
            "\u8bf4\u8bdd\u4eba\u65e0\u6cd5\u5168\u90e8\u81ea\u52a8\u5224\u5b9a\u89d2\u8272\uff0c"
            "\u9ed8\u8ba4\u5148\u51fa\u73b0\u8005=user\u3001\u540e\u51fa\u73b0\u8005=assistant\uff1b"
            "\u5efa\u8bae\u6307\u5b9a persona_speaker"
        )
    elif len(unmapped) == 1 and not persona_speaker:
        n = unmapped[0]
        others = [x for x in unique if x != n]
        if others:
            mapping.setdefault(others[0], "user")
            mapping[n] = "assistant"
        else:
            mapping[n] = "user"
        warnings.append("\u4ec5\u8bc6\u522b\u5230\u4e00\u4e2a\u8bf4\u8bdd\u4eba\uff0c\u65e0\u6cd5\u53ef\u9760\u533a\u5206 user/assistant")

    for n in unique:
        mapping.setdefault(n, "user")

    return mapping, warnings


def _merge_turns(rows: list[tuple[str, str]], name_to_role: dict[str, str]) -> list[dict]:
    turns: list[dict] = []
    for name, body in rows:
        role = name_to_role.get(name, "user")
        content = (body or "").strip()
        if not content:
            continue
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"] += "\n" + content
        else:
            turns.append({"role": role, "content": content})
    return turns


def _pair_rounds(turns: list[dict]) -> list[dict]:
    rounds: list[dict] = []
    pending_user: str | None = None
    for t in turns:
        role = t.get("role")
        content = str(t.get("content") or "").strip()
        if not content:
            continue
        if role == "user":
            pending_user = content
        elif role == "assistant" and pending_user:
            rounds.append({"user": pending_user, "assistant": content})
            pending_user = None
    return rounds


def _parse_dialogue_bracket(text: str, *, persona_speaker: str | None) -> dict[str, Any]:
    all_rounds: list[dict] = []
    warnings: list[str] = []

    for chunk in _split_hard_rounds(text):
        rows = _bracket_speaker_lines(chunk)
        if not rows:
            continue
        chunk_names = [n for n, _ in rows]
        name_to_role, w = _map_speakers(
            list(dict.fromkeys(chunk_names)),
            persona_speaker=persona_speaker,
        )
        warnings.extend(w)
        turns = _merge_turns(rows, name_to_role)
        all_rounds.extend(_pair_rounds(turns))

    stats = _speaker_stats(_bracket_speaker_lines(text))
    return {
        "mode": "dialogue",
        "dialect": "bracket",
        "rounds": all_rounds,
        "speakers": [
            {"name": k, "turns": v["turns"], "chars": v["chars"]}
            for k, v in sorted(stats.items(), key=lambda x: -x[1]["turns"])
        ],
        "warnings": list(dict.fromkeys(warnings)),
    }


def _parse_dialogue_colon(text: str, *, persona_speaker: str | None) -> dict[str, Any]:
    all_rounds: list[dict] = []
    warnings: list[str] = []
    rows = _colon_speaker_lines(text)
    names = [n for n, _ in rows]
    name_to_role, w = _map_speakers(list(dict.fromkeys(names)), persona_speaker=persona_speaker)
    warnings.extend(w)
    for chunk in _split_hard_rounds(text):
        chunk_rows = _colon_speaker_lines(chunk)
        if not chunk_rows:
            continue
        turns = _merge_turns(chunk_rows, name_to_role)
        all_rounds.extend(_pair_rounds(turns))

    stats = _speaker_stats(rows)
    return {
        "mode": "dialogue",
        "dialect": "colon",
        "rounds": all_rounds,
        "speakers": [
            {"name": k, "turns": v["turns"], "chars": v["chars"]}
            for k, v in sorted(stats.items(), key=lambda x: -x[1]["turns"])
        ],
        "warnings": list(dict.fromkeys(warnings)),
    }


def _parse_corpus_segments(text: str, *, strict: bool = True) -> list[str]:
    raw = (text or "").replace("\r\n", "\n").strip()
    if not raw:
        return []
    blocks = re.split(r"\n\s*\n+", raw)
    segments: list[str] = []
    for block in blocks:
        s = block.strip()
        s = _PREFIX_QUOTE_RE.sub("", s)
        s = _PREFIX_NUM_RE.sub("", s).strip()
        if not s:
            continue
        if len(s) < 10 and segments:
            segments[-1] = (segments[-1] + " " + s).strip()
            continue
        if len(s) > 240:
            parts = re.split(r"(?<=[\u3002\uFF01\uFF1F!?])", s)
            buf = ""
            for p in parts:
                buf += p
                if len(buf) >= 80:
                    segments.append(buf.strip())
                    buf = ""
            if buf.strip():
                segments.append(buf.strip())
        else:
            segments.append(s)

    if strict:
        total = sum(len(x) for x in segments)
        if len(segments) < _CORPUS_MIN_SEGMENTS or total < _CORPUS_MIN_CHARS:
            return []
    return segments


def parse_sample(text: str, *, persona_speaker: str | None = None, mode: str = "auto") -> dict[str, Any]:
    detected = detect_sample_format(text)
    force = (mode or "auto").strip().lower()
    if force == "dialogue":
        detected = {**detected, "mode": "dialogue"}
    elif force == "corpus":
        detected = {**detected, "mode": "corpus"}

    if detected.get("mode") == "corpus":
        segments = _parse_corpus_segments(text, strict=True)
        total = sum(len(s) for s in segments)
        warnings = list(detected.get("warnings") or [])
        if not segments:
            warnings.append(
                f"\u8bed\u6599\u4e0d\u8db3\uff1a\u81f3\u5c11 {_CORPUS_MIN_SEGMENTS} \u6bb5\u4e14 {_CORPUS_MIN_CHARS} \u5b57"
            )
        return {
            "mode": "corpus",
            "segments": segments,
            "speakers": [],
            "warnings": warnings,
            "corpus_chars": total,
        }

    dialect = detected.get("dialect") or "bracket"
    if dialect == "colon":
        out = _parse_dialogue_colon(text, persona_speaker=persona_speaker)
    else:
        out = _parse_dialogue_bracket(text, persona_speaker=persona_speaker)
    if not out.get("rounds"):
        alt = (
            _parse_dialogue_colon(text, persona_speaker=persona_speaker)
            if dialect == "bracket"
            else _parse_dialogue_bracket(text, persona_speaker=persona_speaker)
        )
        if len(alt.get("rounds") or []) > len(out.get("rounds") or []):
            out = alt
    return out
