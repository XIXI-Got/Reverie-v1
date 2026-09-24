# ============================================================
# Module: Surfacing hub (surfacing_hub.py)
# Unified card/chain surfacing entry (replaces BucketManager.search_for_surfacing).
# ============================================================

from __future__ import annotations

import logging
from typing import Any

from chain_surfacing import ChainSurfacing
from utils import normalize_project_id

logger = logging.getLogger("ember.surfacing_hub")


class SurfacingHub:
    """Chain-first surfacing for chat, REST breath, and memory tools."""

    def __init__(
        self,
        config: dict,
        *,
        card_store: Any = None,
        chain_store: Any = None,
        topic_index: Any = None,
    ):
        self.config = config
        self.card_store = card_store
        self.chain_store = chain_store
        self.topic_index = topic_index

    async def search(
        self,
        query: str,
        *,
        limit: int | None = None,
        project_id: str = "",
        domain_filter: list[str] | None = None,
        config: dict | None = None,
    ) -> list[dict]:
        """Card/chain surfacing hits (same dict shape as legacy search_for_surfacing)."""
        del domain_filter  # chain path never applied domain_filter; kept for call-site compat
        cfg = dict(config if config is not None else self.config)
        surf = cfg.get("surfacing", {}) or {}
        eff_limit = limit or int(surf.get("max_per_message", 3))
        norm_pid = normalize_project_id(project_id)

        if norm_pid:
            session = dict(cfg.get("surfacing_session") or {})
            session["conversation_mode"] = "project"
            session["project_id"] = norm_pid
            cfg["surfacing_session"] = session

        chains_cfg = cfg.get("chains", {}) or {}
        if not chains_cfg.get("enabled", True):
            return []

        cs = ChainSurfacing(cfg)
        hits = await cs.surfacing_search(
            query,
            limit=max(eff_limit, 8),
            config=cfg,
        )
        if not hits:
            return []
        return hits[: eff_limit if eff_limit else len(hits)]
