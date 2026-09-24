# ============================================================
# Module: Memory Ref Resolver (ref_resolver.py)
# Parse ref:xxx mentions in user text. Slug helpers are shared by
# card_surfacing / chain_surfacing / chat_engine.
# (Bucket-side resolution retired in cleanup A5.)
# ============================================================

from __future__ import annotations

import re

# ref:love-letter / REF:rule-tweak
REF_MENTION_RE = re.compile(r"(?:ref|REF):([\w][\w\-]*)")


def extract_ref_mentions(text: str) -> list[str]:
    """Return unique ref slugs mentioned in user text (without ref: prefix)."""
    if not text:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for m in REF_MENTION_RE.finditer(text):
        slug = (m.group(1) or "").strip().lower()
        if slug and slug not in seen:
            seen.add(slug)
            out.append(slug)
    return out


def normalize_ref_slug(ref: str | None) -> str:
    return (ref or "").strip().lower().removeprefix("ref:")
