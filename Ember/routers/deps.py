"""Shared dependencies, engine wiring, and response helpers for REST routers."""

import os
import logging

import yaml
from fastapi.responses import JSONResponse

from env_config import get_env, write_env_var
from llm_providers import bind_chat_model, find_provider, public_providers
from utils import load_config, setup_logging, config_path
from chat_engine import ConversationStore, ChatEngine
from bucket_manager import BucketManager
from dehydrator import Dehydrator
from decay_engine import DecayEngine
from decay_manager import DecayManager
from card_store import CardStore
from memory_group_store import MemoryGroupStore
from dedup_engine import DedupEngine
from embedding_engine import EmbeddingEngine
from memory_service import MemoryService
from surfacing_hub import SurfacingHub
from ingest_engine import IngestEngine
from topic_mixer import TopicMixer
from sleep import SleepEngine, SleepScheduler
from query_expansion import QueryExpander
from llm_rerank import LLMReranker
from subjective_time import SubjectiveTimeEngine
from snapshot import init_snapshot
from integrity import init_integrity, bind_stores as bind_integrity_stores

# --- v3 Cognitive pipeline engines ---
from ember_embedding import EmberEmbeddingStore
from ember_store import EmberStore
from wander_types import (
    WanderResult, WanderSeed, WanderHit,
    ActivationResult, ActivationNode,
    UnifiedWanderResult, MergedHit,
    SleepBridge, SleepBridgeResult,
    EdgeTypeWeights,
)

_CONFIG_PATH = config_path()
config = load_config()
setup_logging(config.get("log_level", "INFO"))
logger = logging.getLogger("ember.api")
init_snapshot(config)


def _chains_settings_snapshot() -> dict:
    chains = config.get("chains", {}) or {}
    sort_mode = str(chains.get("extraction_sort", "narrative")).strip().lower()
    if sort_mode not in ("narrative", "timeline", "by_topic"):
        sort_mode = "narrative"
    return {
        "enabled": bool(chains.get("enabled", True)),
        "extraction_sort": sort_mode,
        "timeline_max_nodes": int(chains.get("timeline_max_nodes", 12)),
        "timeline_max_chars": int(chains.get("timeline_max_chars", 3200)),
    }


def _patch_chains_config(updates: dict) -> dict:
    """Merge chains.* into in-memory config and persist to config.ember.yaml."""
    global config
    allowed = {"enabled", "extraction_sort", "timeline_max_nodes", "timeline_max_chars"}
    chains = dict(config.get("chains", {}) or {})
    for key, val in updates.items():
        if key not in allowed:
            continue
        if key == "extraction_sort":
            mode = str(val).strip().lower()
            if mode not in ("narrative", "timeline", "by_topic"):
                continue
            chains[key] = mode
        elif key == "enabled":
            chains[key] = bool(val)
        elif key in ("timeline_max_nodes", "timeline_max_chars"):
            chains[key] = max(1, int(val))
    config["chains"] = chains

    try:
        on_disk: dict = {}
        if os.path.isfile(_CONFIG_PATH):
            with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                on_disk = yaml.safe_load(f) or {}
        on_disk.setdefault("chains", {}).update(chains)
        with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
            yaml.dump(on_disk, f, default_flow_style=False, allow_unicode=True, sort_keys=False)
    except Exception as e:
        logger.warning(f"chains config persist failed: {e}")

    return _chains_settings_snapshot()


def _memory_match_settings_snapshot() -> dict:
    mm = config.get("memory_match", {}) or {}
    mode = str(mm.get("default_mode", "fuzzy")).strip().lower()
    if mode not in ("fuzzy", "exact"):
        mode = "fuzzy"
    return {
        "default_mode": mode,
        "semantic_associations": bool(mm.get("semantic_associations", False)),
        "use_static_associations": bool(mm.get("use_static_associations", True)),
        "semantic_min_cosine": float(mm.get("semantic_min_cosine", 0.55)),
    }


def _surfacing_settings_snapshot() -> dict:
    surf = config.get("surfacing", {}) or {}
    return {
        "auto_surface_on_message": bool(surf.get("auto_surface_on_message", True)),
        "history_gap_turns": max(0, int(surf.get("history_gap_turns", 1))),
    }


def _patch_surfacing_config(updates: dict) -> dict:
    global config
    allowed = {"auto_surface_on_message", "history_gap_turns"}
    surf = dict(config.get("surfacing", {}) or {})
    for key, val in updates.items():
        if key not in allowed:
            continue
        if key == "auto_surface_on_message":
            surf[key] = bool(val)
        elif key == "history_gap_turns":
            surf[key] = max(0, min(int(val), 8))
    config["surfacing"] = surf
    try:
        on_disk: dict = {}
        if os.path.isfile(_CONFIG_PATH):
            with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                on_disk = yaml.safe_load(f) or {}
        on_disk.setdefault("surfacing", {}).update(
            {k: surf[k] for k in allowed if k in surf}
        )
        with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
            yaml.safe_dump(on_disk, f, allow_unicode=True, sort_keys=False)
    except Exception as e:
        logger.warning(f"surfacing config persist failed: {e}")
    return _surfacing_settings_snapshot()




def _context_budget_settings_snapshot() -> dict:
    from context_budget import (
        budget_cfg,
        memory_budget_soft_cap,
        memory_budget_tokens,
        resolve_total_budget_tokens,
        snap_memory_share,
    )

    bcfg = budget_cfg(config)
    chat_model = str((config.get("chat") or {}).get("model") or "")
    surf = config.get("surfacing", {}) or {}
    share = snap_memory_share(bcfg.get("memory_share"))
    return {
        "memory_share": share,
        "surface_tier": float(bcfg.get("surface_tier") if bcfg.get("surface_tier") is not None else 0.5),
        "surface_max_items": int(bcfg.get("surface_max_items") or 6),
        "compress_strength": float(bcfg.get("compress_strength") or 0.5),
        "per_item_max_tokens": int(bcfg.get("per_item_max_tokens") or 400),
        "total_budget": int(bcfg.get("total_budget") or 0),
        "total_budget_resolved": resolve_total_budget_tokens(config, chat_model),
        "memory_budget_resolved": memory_budget_tokens(config, chat_model),
        "memory_budget_soft_cap": memory_budget_soft_cap(config, chat_model),
        "min_retrieval_score": float(surf.get("min_retrieval_score") or 0.65),
        "max_per_message": int(surf.get("max_per_message") or 2),
    }


def _patch_context_budget_config(updates: dict) -> dict:
    global config
    from context_budget import budget_cfg, snap_memory_share

    allowed = {
        "memory_share", "surface_tier", "surface_max_items",
        "compress_strength", "per_item_max_tokens", "total_budget",
    }
    bcfg = dict(budget_cfg(config))
    for key, val in updates.items():
        if key not in allowed:
            continue
        if key == "memory_share":
            bcfg[key] = snap_memory_share(val)
        elif key == "surface_tier":
            bcfg[key] = max(0.0, min(float(val), 1.0))
        elif key == "compress_strength":
            bcfg[key] = max(0.1, min(float(val), 1.0))
        elif key in ("surface_max_items", "per_item_max_tokens", "total_budget"):
            bcfg[key] = max(0, int(val))
    config["context_budget"] = bcfg
    try:
        on_disk: dict = {}
        if os.path.isfile(_CONFIG_PATH):
            with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                on_disk = yaml.safe_load(f) or {}
        on_disk["context_budget"] = {
            **(on_disk.get("context_budget") or {}),
            **{k: bcfg[k] for k in allowed if k in bcfg},
        }
        with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
            yaml.safe_dump(on_disk, f, allow_unicode=True, sort_keys=False)
    except Exception as e:
        logger.warning(f"context_budget config persist failed: {e}")
    return _context_budget_settings_snapshot()

def _patch_memory_match_config(updates: dict) -> dict:
    global config
    allowed = {
        "default_mode", "semantic_associations", "use_static_associations", "semantic_min_cosine",
    }
    mm = dict(config.get("memory_match", {}) or {})
    for key, val in updates.items():
        if key not in allowed:
            continue
        if key == "default_mode":
            mode = str(val).strip().lower()
            if mode in ("fuzzy", "exact"):
                mm[key] = mode
        elif key == "semantic_associations":
            mm[key] = bool(val)
        elif key == "use_static_associations":
            mm[key] = bool(val)
        elif key == "semantic_min_cosine":
            mm[key] = max(0.0, min(1.0, float(val)))
    config["memory_match"] = mm
    try:
        on_disk: dict = {}
        if os.path.isfile(_CONFIG_PATH):
            with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                on_disk = yaml.safe_load(f) or {}
        on_disk.setdefault("memory_match", {}).update(mm)
        with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
            yaml.dump(on_disk, f, default_flow_style=False, allow_unicode=True, sort_keys=False)
    except Exception as e:
        logger.warning(f"memory_match config persist failed: {e}")
    return _memory_match_settings_snapshot()


# --- Initialize engines (same wiring as server.py, no MCP globals) ---
embedding_engine = EmbeddingEngine(config)
bucket_mgr = BucketManager(config, embedding_engine=embedding_engine)
dehydrator = Dehydrator(config)
subjective_time = SubjectiveTimeEngine(config)
dedup_engine = DedupEngine(config, bucket_mgr, embedding_engine, dehydrator)
decay_engine = DecayEngine(
    config, bucket_mgr, subjective_time=subjective_time, dedup_engine=dedup_engine,
)
card_store = CardStore(config)
surfacing_hub = SurfacingHub(
    config,
    card_store=card_store,
    chain_store=None,
    topic_index=None,
)
memory_group_store = MemoryGroupStore(config)
init_integrity(config)
bind_integrity_stores(
    bucket_mgr,
    card_store,
    card_store.chains,
    memory_group_store,
)

# --- v3 Cognitive pipeline engines ---
ember_embedding = EmberEmbeddingStore(config)
ember_store = EmberStore(config)
card_decay = DecayManager(
    config,
    card_store=card_store,
    subjective_time=subjective_time,
    impression_store=ember_store.impressions,
)
try:
    ember_store.set_embedding_engine(ember_embedding)
except Exception as e:
    logger.warning("EmberStore embedding engine injection failed: %s", e)

# topic_mixer: dual-path (CardStore primary, old bucket_mgr fallback)
topic_mixer = TopicMixer(
    config, bucket_mgr, embedding_engine,
    card_store=card_store,
    ember_embedding=ember_embedding,
)
try:
    sleep_engine = SleepEngine(
        config, bucket_mgr, embedding_engine,
        card_store=card_store,
        ember_embedding=ember_embedding,
    )
except Exception as e:
    logger.warning(f"SleepEngine init failed (sleep endpoint will report unavailable): {e}")
    sleep_engine = None
sleep_scheduler = SleepScheduler(config, sleep_engine)
ingest_engine = IngestEngine(config, bucket_mgr, embedding_engine)
query_expander = QueryExpander(config)
llm_reranker = LLMReranker(config)
conversation_store = ConversationStore(config.get("buckets_dir", "buckets"))
memory_service = MemoryService(
    config,
    dehydrator,
    subjective_time,
    query_expander=query_expander,
    llm_reranker=llm_reranker,
    topic_mixer=topic_mixer,
    card_store=card_store,
    ember_embedding=ember_embedding,
    sleep_engine=sleep_engine,
    surfacing_hub=surfacing_hub,
    card_decay=card_decay,
)


def build_chat_engine(cfg):
    """Construct ChatEngine with full cognitive pipeline injections."""
    return ChatEngine(
        cfg, conversation_store, bucket_mgr, decay_engine, dehydrator, memory_service,
        embedding_engine=embedding_engine,
        impression_store=ember_store.impressions,
        cognitive_store=ember_store,
        ember_embedding=ember_embedding,
        surfacing_hub=surfacing_hub,
    )


chat_engine = build_chat_engine(config)


def _ok(data):
    return {"success": True, "data": data, "error": None}


def _err(message: str, status_code: int = 400):
    return JSONResponse(
        status_code=status_code,
        content={"success": False, "data": None, "error": message},
    )


async def _embed_bucket_after_create(bucket_id: str, fallback_content: str) -> None:
    """
    Generate and store embedding for a new bucket (same pattern as server.py hold()).
    Uses stored file content when available so vectors match the written .md body.
    """
    if not embedding_engine or not getattr(embedding_engine, "enabled", False):
        return
    try:
        stored = await bucket_mgr.get(bucket_id)
        text = (stored.get("content") if stored else None) or fallback_content
        if not text or not str(text).strip():
            return
        ok = await embedding_engine.enqueue_write(bucket_id, str(text))
        if ok:
            logger.info(f"Embedding queued for bucket {bucket_id}")
        else:
            logger.warning(
                f"Embedding not queued for {bucket_id} "
                "(engine disabled, empty content, or queue full)"
            )
    except Exception as e:
        logger.warning(f"Embedding generation failed for {bucket_id} (non-fatal): {e}")


def _mask_secret(value: str) -> str:
    v = (value or "").strip()
    if not v:
        return "(未配置)"
    if len(v) <= 8:
        return "****"
    return f"{v[:4]}…{v[-4:]}"


def _config_snapshot() -> dict:
    """Return full runtime config (dehydration + embedding) for GET /api/config."""
    dehy = dict(config.get("dehydration", {}) or {})
    embed = dict(config.get("embedding", {}) or {})
    dehy_key = (dehy.get("api_key") or get_env("REVERIE_API_KEY") or "").strip()
    embed_key = (embed.get("api_key") or dehy_key or "").strip()
    embed_base = (embed.get("base_url") or dehy.get("base_url") or "").strip()
    decay = dict(config.get("decay", {}) or {})
    return {
        "dehydration": {
            "model": dehy.get("model", "deepseek-chat"),
            "base_url": dehy.get("base_url", ""),
            "api_key_masked": _mask_secret(dehy_key),
            "api_key_configured": bool(dehy_key),
            "max_tokens": dehy.get("max_tokens", 4096),
            "temperature": dehy.get("temperature", 0.7),
        },
        "embedding": {
            "enabled": bool(getattr(embedding_engine, "enabled", False)),
            "model": embed.get("model", "nomic-embed-text"),
            "base_url": embed_base,
            "api_key_masked": _mask_secret(embed_key),
            "api_key_configured": bool(embed_key),
        },
        "decay": {
            "lambda": decay.get("lambda", 0.05),
            "threshold": decay.get("threshold", 0.3),
            "check_interval_hours": decay.get("check_interval_hours", 24),
            "archive_threshold": decay.get("archive_threshold", 0.1),
        },
        "llm_providers": public_providers(config),
        "llm_roles": dict(config.get("llm_roles") or {}),
    }


def _strip_secret_fields(section: dict) -> dict:
    """Remove api_key before persisting to tracked config files."""
    return {k: v for k, v in section.items() if k != "api_key"}


def _persist_runtime_config_yaml(dehy: dict, embed: dict, decay: dict | None = None) -> None:
    """Persist non-secret runtime config to config.ember.yaml.

    API keys are stored in .env only (see _patch_config) so git-tracked YAML
    never receives secrets.
    """
    on_disk: dict = {}
    if os.path.isfile(_CONFIG_PATH):
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            on_disk = yaml.safe_load(f) or {}
    on_disk["dehydration"] = _strip_secret_fields(dehy)
    on_disk["embedding"] = _strip_secret_fields(embed)
    if decay is not None:
        on_disk["decay"] = decay
    roles = config.get("llm_roles")
    if isinstance(roles, dict) and roles:
        on_disk["llm_roles"] = roles
    with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
        yaml.dump(on_disk, f, default_flow_style=False, allow_unicode=True, sort_keys=False)


def _patch_config(updates: dict) -> dict:
    """Apply runtime config changes and persist to disk."""
    global config, embedding_engine, chat_engine, decay_engine, card_decay

    changed = []

    # --- dehydration (LLM) ---
    dehy = dict(config.get("dehydration", {}) or {})
    dehy_updates = updates.get("dehydration", {})
    dehy_allowed = {"model", "base_url", "api_key", "max_tokens", "temperature"}
    for key, val in dehy_updates.items():
        if key not in dehy_allowed:
            continue
        if key == "api_key":
            if val is not None and str(val).strip():
                key_val = str(val).strip()
                pid, spec = find_provider(config, dehy.get("model", ""))
                env_name = str((spec or {}).get("api_key_env") or "REVERIE_API_KEY").strip()
                if env_name == "REVERIE_API_KEY":
                    dehy[key] = key_val
                write_env_var(env_name, key_val)
                changed.append("dehydration.api_key")
            continue
        if val is not None and str(val).strip():
            dehy[key] = str(val).strip()
            changed.append(f"dehydration.{key}")
    config["dehydration"] = dehy
    if "dehydration.model" in changed:
        bind_chat_model(config, dehy.get("model", ""))
        dehy = dict(config.get("dehydration", {}) or {})
        config["dehydration"] = dehy
        if dehy.get("base_url"):
            changed.append("dehydration.base_url")

    # --- embedding ---
    embed = dict(config.get("embedding", {}) or {})
    embed_updates = updates.get("embedding", {})
    embed_allowed = {"enabled", "model", "base_url", "api_key"}
    for key, val in embed_updates.items():
        if key not in embed_allowed:
            continue
        if key == "api_key":
            if val is not None and str(val).strip():
                embed[key] = str(val).strip()
                write_env_var("REVERIE_EMBEDDING_API_KEY", embed[key])
                changed.append("embedding.api_key")
            continue
        if isinstance(val, bool) or (val is not None and str(val).strip()):
            if isinstance(val, bool):
                embed[key] = val
            else:
                embed[key] = str(val).strip()
            changed.append(f"embedding.{key}")
    config["embedding"] = embed

    # --- decay (hot-reload live engines; do not restart archive loops) ---
    decay_result = {}
    decay_updates = updates.get("decay")
    if isinstance(decay_updates, dict) and decay_updates:
        from decay_reload import apply_decay_hot_reload
        decay_result = apply_decay_hot_reload(
            config,
            decay_updates,
            decay_engine=decay_engine,
            card_decay=card_decay,
            buckets_dir=config.get("buckets_dir", "buckets"),
        )
        if decay_result.get("updated"):
            changed.append("decay")

    try:
        _persist_runtime_config_yaml(dehy, embed, config.get("decay"))
    except Exception as e:
        logger.warning(f"config persist failed: {e}")

    llm_or_embed_changed = any(
        c.startswith("dehydration.") or c.startswith("embedding.") for c in changed
    )
    if llm_or_embed_changed:
        # Re-initialize embedding engine for immediate effect
        try:
            from embedding_engine import EmbeddingEngine
            new_ee = EmbeddingEngine(config)
            embedding_engine = new_ee
            logger.info("Embedding engine re-initialized after config change")
        except Exception as e:
            logger.warning(f"Embedding engine re-init failed: {e}")

        # Re-initialize chat engine so new API key / model / base_url take effect immediately
        try:
            new_chat = build_chat_engine(config)
            logger.info(
                "Chat engine re-initialized after config change: available=%s, model=%s, has_key=%s, cognitive_store=%s",
                new_chat.available,
                new_chat.model,
                bool(new_chat.api_key),
                new_chat.cognitive_store is not None,
            )
            chat_engine = new_chat
        except Exception as e:
            logger.warning(f"Chat engine re-init failed: {e}")

    out = {"updated": changed}
    if decay_result:
        out["decay"] = {"from": decay_result.get("from"), "to": decay_result.get("to")}
    return out


def _patch_embedding_enabled(enabled: bool) -> dict:
    """Toggle embedding_enabled and persist immediately."""
    global config, embedding_engine
    embed = dict(config.get("embedding", {}) or {})
    embed["enabled"] = bool(enabled)
    config["embedding"] = embed

    try:
        on_disk: dict = {}
        if os.path.isfile(_CONFIG_PATH):
            with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                on_disk = yaml.safe_load(f) or {}
        on_disk.setdefault("embedding", {})["enabled"] = bool(enabled)
        with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
            yaml.dump(on_disk, f, default_flow_style=False, allow_unicode=True, sort_keys=False)
    except Exception as e:
        logger.warning(f"embedding enabled persist failed: {e}")

    # Re-init embedding engine
    try:
        from embedding_engine import EmbeddingEngine
        new_ee = EmbeddingEngine(config)
        embedding_engine = new_ee
    except Exception as e:
        logger.warning(f"Embedding engine re-init failed: {e}")

    return {"enabled": bool(enabled)}


def _config_summary() -> dict:
    dehy = config.get("dehydration", {}) or {}
    embed = config.get("embedding", {}) or {}
    dehy_key = (dehy.get("api_key") or get_env("REVERIE_API_KEY") or "").strip()
    embed_key = (embed.get("api_key") or dehy_key or "").strip()
    embed_base = (embed.get("base_url") or dehy.get("base_url") or "").strip()
    provider = "Ollama（本地）" if "11434" in embed_base or "ollama" in embed_base.lower() else "OpenAI 兼容 API"
    return {
        "llm": {
            "model": dehy.get("model", "deepseek-chat"),
            "base_url": dehy.get("base_url", ""),
            "api_key": _mask_secret(dehy_key),
            "configured": bool(dehy_key),
        },
        "embedding": {
            "enabled": bool(getattr(embedding_engine, "enabled", False)),
            "model": embed.get("model", "nomic-embed-text"),
            "base_url": embed_base,
            "api_key": _mask_secret(embed_key),
            "provider_hint": provider,
            "setup_hint": (
                "本地 Ollama：embedding.base_url=http://localhost:11434/v1，模型 nomic-embed-text"
                if "11434" in embed_base
                else "云端：在 .env 设置 REVERIE_API_KEY，或 embedding.api_key；不用向量可设 embedding.enabled=false"
            ),
        },
        "session_mode_map": {
            "companion": "idle（待机）",
            "playful": "wandering（漫游）",
            "transient": "sleeping（休憩）",
        },
        "chains": _chains_settings_snapshot(),
    }
