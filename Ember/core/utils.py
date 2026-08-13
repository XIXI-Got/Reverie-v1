# ============================================================
# Module: Common Utilities (utils.py)
# 模块：通用工具函数
#
# Provides config loading, logging init, path safety, ID generation, etc.
# 提供配置加载、日志初始化、路径安全校验、ID 生成等基础能力
#
# Depended on by: server.py, bucket_manager.py, dehydrator.py, decay_engine.py
# 被谁依赖：server.py, bucket_manager.py, dehydrator.py, decay_engine.py
# ============================================================

from __future__ import annotations

import json
import os
import re
import sys
import math
import time
import uuid
import yaml
import logging
import contextlib
import tempfile
import threading
from pathlib import Path
from datetime import datetime


def ensure_dotenv() -> None:
    """Load project .env so REVERIE_* vars are in os.environ."""
    try:
        from dotenv import load_dotenv, find_dotenv
        # Find .env from project root (parent of core/), not core/ itself
        env_path = find_dotenv(usecwd=True)
        if not env_path:
            # fallback: project root = parent of this file's directory
            root = os.path.dirname(os.path.abspath(__file__))
            project_root = os.path.dirname(root)  # go up from core/ to Ember/
            env_path = os.path.join(project_root, ".env")
            if not os.path.exists(env_path):
                env_path = os.path.join(os.path.dirname(project_root), ".env")
        load_dotenv(env_path, override=True)
    except ImportError:
        pass


def config_path() -> str:
    """Resolve path to the Ember YAML config file (env override or config.ember.yaml)."""
    _core_dir = os.path.dirname(os.path.abspath(__file__))
    _project_root = os.path.dirname(_core_dir)
    return (
        os.environ.get("EMBER_CONFIG")
        or os.environ.get("REVERIE_CONFIG")
        or os.path.join(_project_root, "config.ember.yaml")
    )


def _try_lock_exclusive(fd: int) -> bool:
    """Non-blocking exclusive lock on fd (Windows msvcrt / Unix fcntl)."""
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def _unlock_exclusive(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        return
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


@contextlib.contextmanager
def cross_process_file_lock(
    target_path: str,
    *,
    timeout: float = 30.0,
    poll_interval: float = 0.05,
):
    """Exclusive cross-process lock for file writes/deletes (MCP + REST dual process)."""
    target_path = os.path.abspath(target_path)
    lock_path = target_path + ".lock"
    lock_dir = os.path.dirname(lock_path)
    if lock_dir:
        os.makedirs(lock_dir, exist_ok=True)

    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR)
    try:
        deadline = time.monotonic() + timeout
        while not _try_lock_exclusive(fd):
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for file lock: {target_path}")
            time.sleep(poll_interval)
        yield
    finally:
        _unlock_exclusive(fd)
        try:
            os.close(fd)
        except OSError:
            pass


def _replace_with_retry(
    tmp: str,
    path: str,
    *,
    attempts: int = 20,
    delay: float = 0.05,
) -> None:
    """Replace path with tmp.

    On Windows os.replace fails with PermissionError while any other handle
    has the destination open, which readers do without taking the write lock.
    """
    for attempt in range(attempts):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)


def atomic_json_write(
    path: str,
    data: dict,
    *,
    indent: int = 2,
    lock: threading.Lock | None = None,
) -> None:
    """Cross-process safe atomic JSON write (temp file + os.replace)."""
    path = os.path.abspath(path)
    target_dir = os.path.dirname(path) or "."
    os.makedirs(target_dir, exist_ok=True)

    def _write() -> None:
        with cross_process_file_lock(path):
            fd, tmp = tempfile.mkstemp(dir=target_dir, suffix=".json.tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=indent)
                _replace_with_retry(tmp, path)
            except Exception:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise

    if lock is not None:
        with lock:
            _write()
    else:
        _write()


def atomic_text_write(path: str, text: str, *, lock: threading.Lock | None = None) -> None:
    """Cross-process safe atomic text write (temp file + os.replace)."""
    path = os.path.abspath(path)
    target_dir = os.path.dirname(path) or "."
    os.makedirs(target_dir, exist_ok=True)

    def _write() -> None:
        with cross_process_file_lock(path):
            fd, tmp = tempfile.mkstemp(dir=target_dir, suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(text)
                _replace_with_retry(tmp, path)
            except Exception:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise

    if lock is not None:
        with lock:
            _write()
    else:
        _write()


def load_config(path: str = None) -> dict:
    """
    Load configuration file.
    加载配置文件。

    Priority: environment variables > config.ember.yaml > built-in defaults.
    优先级：环境变量 > config.ember.yaml > 内置默认值。
    """
    ensure_dotenv()

    # --- Built-in defaults (fallback so it runs even without config.ember.yaml) ---
    # --- 内置默认配置（兜底，保证即使没有 config.ember.yaml 也能跑）---
    defaults = {
        "transport": "stdio",
        "log_level": "INFO",
        "buckets_dir": os.path.join(os.path.dirname(os.path.abspath(__file__)), "buckets"),
        "merge_threshold": 75,
        "memory": {
            "merge_at_write": True,
        },
        "dehydration": {
            "model": "deepseek-chat",
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "",
            "max_tokens": 1024,
            "temperature": 0.1,
        },
        "decay": {
            "lambda": 0.05,
            "threshold": 0.3,
            "check_interval_hours": 24,
            "emotion_weights": {
                "base": 1.0,
                "arousal_boost": 0.8,
            },
            # Phase 6: per-domain decay overrides (news decays faster as external knowledge)
            "domain_overrides": {
                "news": {
                    "lambda": 0.15,  # higher = faster exponential decay; news won't accumulate forever
                },
            },
        },
        "matching": {
            "fuzzy_threshold": 50,
            "max_results": 5,
        },
        # --- Phase 1: Custom tag weights (from weight_formula section) ---
        "weight_formula": {
            "version": "ebinghaus-v2-x1",
            "custom_tag_base": 0.0,
            "custom_tag_weights": {
                "interest": 3.0,
                "inspiration": 2.5,
                "openness": 2.0,
                "certainty": 1.0,
                "novelty": 1.5,
            },
            "domain_tag_bonus": 0.8,
            "source_type_weights": {
                "human": 1.2,
                "llm": 1.0,
                "llm-reflect": 0.9,
                "imported": 0.8,
                "system": 0.7,
                "legacy": 1.0,
            },
        },
        # --- Phase 2: Dehydrator bypass (enabled=false skips all LLM calls for analyze/digest/dehydrate/merge) ---
        "dehydrator": {
            "enabled": False,
        },
        "embedding": {
            "enabled": True,
            "model": "nomic-embed-text",
            "base_url": "http://localhost:11434/v1",
            "api_key": "ollama",
            "auto_start_ollama": True,
            "pull_on_startup": True,
            "warmup_on_startup": True,
            "startup_wait_seconds": 90,
        },
        # --- Phase 2: Chunk long-memory hierarchical storage ---
        "chunk": {
            "max_chars": 1500,          # content longer than this gets split into chunks at semantic boundaries
            "adjacent_window": 1,       # for breath(include_adjacent_chunks): +/- N siblings to pull
            # legacy chunk keys kept for compatibility with SCHEMA / old digest paths
            "enabled": True,
            "strategy": "semantic_paragraph",
            "max_tokens_per_chunk": 800,
            "overlap_tokens": 80,
            "min_tokens_for_digest": 30,
            "max_chunks_per_grow": 6,
            "embedding_chunk_tokens": 512,
            "embedding_overlap": 64,
        },
        # --- Phase 3: Conversation context buffer for automatic topic awakening ---
        # Rolling window of recent dialogue turns; every N turns auto-construct query and
        # fire internal breath (in RAM only). Claude may optionally call context_peek().
        # --- Chunk mode: baseline | contextual | late_window ---
        "chunking": {
            "mode": "baseline",
            "contextual": {
                "contextualizer_model": "deepseek-chat",
                "provider": "litellm",
                "context_window_turns": 15,
            },
            "late_window": {
                "context_window_turns": 15,
            },
        },
        "context_buffer": {
            "window_size": 5,      # keep last N turns in buffer
            "trigger_every": 3,    # every K turns, auto-trigger internal breath from buffer content
        },
        # --- Phase 4: Vector wander / random topic mixing (topic_mixer) ---
        # Samples idle high-interest memories, mixes their embeddings (softmax+noise) into a
        # synthetic query vector, then retrieves semantically related "tangent" memories.
        # Used by wander() MCP tool for creative exploration / breaking thought loops.
        "wander": {
            "min_interest": 0.3,     # only memories with custom_scores.interest >= this are eligible
            "min_idle_days": 3,      # last_active must be at least this many days ago (idle filter)
            "sample_size": 5,        # how many seed memories to randomly draw for mixing
            "noise_sigma": 0.01,     # stddev of gaussian noise added to softmax weights (for variety)
            "min_cosine": 0.55,      # similarity threshold for synthetic-vector search results
        },
        # --- Phase 5: Sleep mode (background memory consolidation) ---
        # Pure vector clustering on embeddings.db (no LLM calls ever).
        # Finds intra-cluster groups + surprising cross-cluster high-similarity pairs,
        # then appends them (idempotently) to bucket frontmatter.relations via BucketManager.
        # Intended to be called during idle time or on explicit user request.
        "sleep": {
            "cluster_threshold": 0.75,           # min cosine for two memories to be in same cluster (threshold NN)
            "cross_cluster_threshold": 0.70,     # min cosine for "unexpected but related" cross-cluster connection
            "min_cluster_size": 2,               # ignore tiny clusters (noise)
            "max_connections_per_run": 20,       # safety cap on how many new relations to write in one sleep()
        },
        # --- Phase 7: Retrieval optimization (hybrid BM25+cosine, recency boost, context-aware) ---
        # bm25_weight: alpha for final = alpha*bm25 + (1-alpha)*cosine (0.3 balances keyword precision + semantic)
        # recency_gamma: controls exp(-gamma * days) recency bonus multiplier on fused score (higher = stronger preference for recently activated)
        # context_weight: proportion hint for how much Phase3 buffer context influences augmented query (lower = context has less pull)
        # use_context_by_default: whether breath(query) auto-enriches with recent buffer turns (Claude can override per-call with use_context=False)
        "retrieval": {
            "bm25_weight": 0.3,
            "recency_gamma": 0.1,
            "context_weight": 0.3,
            "use_context_by_default": True,
        },
        "topic_slicing": {
            "model": "deepseek-v4-pro",
            "base_url": "https://api.deepseek.com/v1",
            "max_tokens": 8192,
            "temperature": 0,
            "timeout_seconds": 600,
            "thinking_enabled": False,
            "max_nodes_per_card": 6,
            "auto_split_oversized": True,
        },
        "cards": {
            "enabled": True,
            "adjacent_pull": 1,
            "adjacent_pull_intent": 0,
            "adjacent_pull_retrospective": 1,
            "full_chain_on_strong_match": True,
            "full_chain_ref_only": True,
            "full_chain_match_score": 55,
            "timeline_tail_enabled": True,
            "timeline_tail_on_greeting": True,
            "timeline_tail_count": 1,
            "timeline_tail_include_prev": True,
            "timeline_tail_with_match": False,
            "topic_switch_min_score": 18,
            "fuzzy_group_min_cards": 3,
            "category_decay": {
                "技术知识": {"lambda_multiplier": 2.5},
                "观点讨论": {"lambda_multiplier": 2.0},
                "个人记忆": {"lambda_multiplier": 1.0},
                "未分类": {"lambda_multiplier": 1.0},
            },
        },
        # Web chat auto-surface + weight-pool surfacing (path A/B) tuning
        "chains": {
            "enabled": True,
            "default_surface_mode": "narrative",
            "extraction_sort": "narrative",
            "narrative_context_before": 1,
            "narrative_context_after": 1,
            "narrative_window_max": 2,
            "narrative_window_ai_select": True,
            "narrative_max_chars": 2400,
            "timeline_max_nodes": 12,
            "timeline_max_chars": 3200,
            "surfacing_fuzzy_fallback": True,
            "continuity_enabled": True,
            "continuity_context_turns": 3,
            "continuity_backfill_nodes": 1,
            "continuity_forward_nodes": 2,
            "continuity_ttl_messages": 4,
            "topic_fallback_tail_nodes": 4,
            "surfacing": {
                "topic_keywords": {},
            },
        },
        "memory_match": {
            "default_mode": "fuzzy",
            "use_static_associations": True,
            "semantic_associations": True,
            "semantic_min_cosine": 0.55,
            "content_anchor_enabled": True,
            "content_anchor_penalty": 0.15,
            "associations": {},
        },
        "surfacing": {
            "min_card_retrieval_score": 0.45,
            "surface_persist_turns": 5,
            "surface_persist_grace_turns": 2,
            "max_idle_days": 14,
            "session_hook_enabled": True,
            "use_session_context": True,
            "auto_surface_on_message": True,
            "history_gap_turns": 1,
            "match_mode": "fuzzy",
            "chain_text_match_score": 0.92,
            "retrieval_mode": "vector_primary",
            "min_cosine": 0.65,
            "cosine_bypass": 0.75,
            "use_tag_gate": False,
            "tag_coarse_fuzz": 28,
            "recency_weight": 0.05,
            "min_retrieval_score": 0.75,
            "max_per_message": 3,
            "min_query_chars": 6,
            "query_patterns": {
                "detail": [
                    "怎么", "如何", "哪一", "哪句", "具体", "细节", "原文", "什么意思", "解释一下", "步骤",
                ],
                "retrospective": [
                    "之前", "还记得", "有没有", "提到过", "聊过", "回忆", "追溯", "那次", "当时", "回溯",
                    "有没有说过", "你还记得",
                ],
                "retrospective_followup": ["之前", "上次", "那时"],
                "retrospective_verbs": ["聊", "说", "提到"],
                "emotion_intent": [
                    r"i\s*love\s*u", "表白", "喜欢你", "爱你", "想念", "好可爱", "生气", "难过", "开心", "感动",
                ],
                "continuation": [
                    "嗯", "好的", "好", "ok", "继续", "然后呢", "对了", "还有", "后来", "接下来",
                    "是的", "行", "可以", "明白", "懂了",
                ],
                "generic_greeting": [
                    "你好", "嗨", "哈喽", "hello", "hi", "早上好", "晚上好", "在吗",
                ],
            },
        },
        # --- Phase 8: Subjective time tick counter + session mode ---
        "subjective_time": {
            "enabled": True,
            "ticks_per_subjective_day": 48,
            "default_mode": "companion",
        },
    }

    # --- Load user config from YAML file ---
    # --- 从 YAML 文件加载用户自定义配置 ---
    resolved_path = path if path is not None else config_path()

    config = defaults.copy()
    if os.path.exists(resolved_path):
        try:
            with open(resolved_path, "r", encoding="utf-8") as f:
                file_config = yaml.safe_load(f) or {}
            if isinstance(file_config, dict):
                config = _deep_merge(defaults, file_config)
            else:
                logging.warning(
                    f"Config file is not a valid YAML dict, using defaults / "
                    f"配置文件不是有效的 YAML 字典，使用默认配置: {resolved_path}"
                )
        except yaml.YAMLError as e:
            logging.warning(
                f"Failed to parse config file, using defaults / "
                f"配置文件解析失败，使用默认配置: {e}"
            )

    # --- Environment variable overrides (REVERIE_*) ---
    from env_config import get_env

    env_api_key = get_env("REVERIE_API_KEY")
    if env_api_key:
        config.setdefault("dehydration", {})["api_key"] = env_api_key

    env_base_url = get_env("REVERIE_BASE_URL")
    if env_base_url:
        config.setdefault("dehydration", {})["base_url"] = env_base_url

    env_transport = get_env("REVERIE_TRANSPORT")
    if env_transport:
        config["transport"] = env_transport

    env_buckets_dir = get_env("REVERIE_BUCKETS_DIR")
    if env_buckets_dir:
        config["buckets_dir"] = env_buckets_dir

    env_dehy_model = get_env("REVERIE_DEHYDRATION_MODEL")
    if env_dehy_model:
        config.setdefault("dehydration", {})["model"] = env_dehy_model

    env_dehy_base_url = get_env("REVERIE_DEHYDRATION_BASE_URL")
    if env_dehy_base_url:
        config.setdefault("dehydration", {})["base_url"] = env_dehy_base_url

    env_embed_model = get_env("REVERIE_EMBEDDING_MODEL")
    if env_embed_model:
        config["embedding"]["model"] = config["embedding"].get("model") or env_embed_model

    env_embed_base_url = get_env("REVERIE_EMBEDDING_BASE_URL")
    if env_embed_base_url:
        config["embedding"]["base_url"] = config["embedding"].get("base_url") or env_embed_base_url

    # Separate embedding API key (e.g. Alibaba Bailian/DashScope) when the
    # embedding provider differs from the LLM provider. Falls back to
    # REVERIE_API_KEY inside EmbeddingEngine when left unset.
    env_embed_api_key = get_env("REVERIE_EMBEDDING_API_KEY")
    if env_embed_api_key:
        config.setdefault("embedding", {})["api_key"] = env_embed_api_key

    # --- Ensure bucket storage directories exist ---
    # --- 确保记忆桶存储目录存在 ---
    buckets_dir = config["buckets_dir"]
    for subdir in ["permanent", "dynamic", "archive"]:
        os.makedirs(os.path.join(buckets_dir, subdir), exist_ok=True)

    return config


def derived_dir(config: dict | None = None) -> str:
    """Path to buckets/derived (rebuildable derived artifacts)."""
    cfg = config or load_config()
    return os.path.join(cfg["buckets_dir"], "derived")


def _deep_merge(base: dict, override: dict) -> dict:
    """
    Deep-merge two dicts; override values take precedence.
    深度合并两个字典，override 的值覆盖 base。
    """
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def setup_logging(level: str = "INFO") -> None:
    """
    Initialize logging system.
    初始化日志系统。

    Note: In MCP stdio mode, stdout is occupied by the protocol;
    logs must go to stderr.
    注意：MCP stdio 模式下 stdout 被协议占用，日志只能走 stderr。
    """
    log_level = getattr(logging, level.upper(), None)
    if not isinstance(log_level, int):
        log_level = logging.INFO

    logging.basicConfig(
        level=log_level,
        format="[%(asctime)s] %(name)s %(levelname)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler()],  # StreamHandler defaults to stderr
    )


def generate_bucket_id() -> str:
    """
    Generate a unique bucket ID (12-char short UUID for readability).
    生成唯一的记忆桶 ID（12 位短 UUID，方便人类阅读）。
    """
    return uuid.uuid4().hex[:12]


def strip_wikilinks(text: str) -> str:
    """
    Remove Obsidian wikilink brackets: [[word]] → word
    去除 Obsidian 双链括号
    """
    return re.sub(r"\[\[([^\]]+)\]\]", r"\1", text) if text else text


def sanitize_name(name: str) -> str:
    """
    Sanitize bucket name, keeping only safe characters.
    Prevents path traversal attacks (e.g. ../../etc/passwd).
    清洗桶名称，只保留安全字符。防止路径遍历攻击。
    """
    if not isinstance(name, str):
        return "unnamed"
    cleaned = re.sub(r"[^\w\s\u4e00-\u9fff-]", "", name, flags=re.UNICODE)
    cleaned = cleaned.strip()[:80]
    return cleaned if cleaned else "unnamed"


def safe_path(base_dir: str, filename: str) -> Path:
    """
    Construct a safe file path, ensuring it stays within base_dir.
    Prevents directory traversal.
    构造安全的文件路径，确保最终路径始终在 base_dir 内部。
    """
    base = Path(base_dir).resolve()
    target = (base / filename).resolve()
    if not str(target).startswith(str(base)):
        raise ValueError(
            f"Path safety check failed / 路径安全检查失败: "
            f"{target} is not inside / 不在 {base} 内"
        )
    return target


def count_tokens_approx(text: str) -> int:
    """
    Rough token count estimate.
    粗略估算 token 数。

    Chinese ≈ 1 char = 1.5 tokens, English ≈ 1 word = 1.3 tokens.
    Used to decide whether dehydration is needed; precision not required.
    中文 ≈ 1字=1.5token，英文 ≈ 1词=1.3token。
    用于判断是否需要脱水压缩，不追求精确。
    """
    if not text:
        return 0
    chinese_chars = len(re.findall(r"[\u4e00-\u9fff]", text))
    english_words = len(re.findall(r"[a-zA-Z]+", text))
    return int(chinese_chars * 1.5 + english_words * 1.3 + len(text) * 0.05)


def clamp_score(value, low: float = 0.0, high: float = 1.0) -> float:
    """Saturate a numeric score to [low, high] (default [0, 1])."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return float(low)
    if math.isnan(v):
        return float(low)
    return max(float(low), min(float(high), v))


def now_iso() -> str:
    """
    Return current time as ISO format string.
    返回当前时间的 ISO 格式字符串。
    """
    return datetime.now().isoformat(timespec="seconds")


X_META_MAX_BYTES = 8192


def normalize_project_id(project_id: str | None) -> str:
    """Normalize project_id: lowercase, trimmed. Empty string = unscoped (legacy)."""
    if not project_id:
        return ""
    return str(project_id).strip().lower()


def validate_x_meta(x_meta: dict | None) -> dict | None:
    """Validate x_meta: JSON-serializable dict, total size ≤ 8KB.

    Pass-through slot for structured fields (not indexed, not scored).
    Decision memories (type=decision) convention: why, alternatives, outcome,
    session_id. Validity uses frontmatter ``resolved`` (false = still_valid).
    """
    if x_meta is None:
        return None
    if not isinstance(x_meta, dict):
        raise ValueError("x_meta must be a dict")
    try:
        encoded = json.dumps(x_meta, ensure_ascii=False)
    except (TypeError, ValueError) as e:
        raise ValueError(f"x_meta must be JSON-serializable: {e}") from e
    if len(encoded.encode("utf-8")) > X_META_MAX_BYTES:
        raise ValueError(f"x_meta exceeds maximum size of {X_META_MAX_BYTES} bytes")
    return x_meta


def parse_x_meta_input(value) -> dict | None:
    """Accept x_meta as dict, JSON string, or None for API/MCP callers."""
    if value is None or value == "":
        return None
    if isinstance(value, dict):
        return validate_x_meta(value)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as e:
            raise ValueError(f"x_meta invalid JSON: {e}") from e
        if not isinstance(parsed, dict):
            raise ValueError("x_meta must be a JSON object")
        return validate_x_meta(parsed)
    raise ValueError("x_meta must be a dict or JSON string")


class MemoryImmutableError(Exception):
    """Raised when a write targets an immutable memory bucket, card, or group."""

    def __init__(self, item_id: str, item_type: str = "bucket"):
        self.item_id = item_id
        self.item_type = item_type
        if item_type == "card":
            msg = f"Memory card {item_id} is immutable and cannot be modified or deleted"
        elif item_type == "group":
            msg = f"Memory group {item_id} is locked and cannot be modified or deleted"
        else:
            msg = f"Memory bucket {item_id} is immutable and cannot be modified or deleted"
        super().__init__(msg)


def split_content_by_semantic_boundaries(content: str, max_chars: int) -> list[str]:
    """
    Phase 2: Split long content into chunks at semantic paragraph/sentence boundaries.
    按语义段落边界切分（优先 \n\n，其次句号/换行/标点），每个 chunk <= max_chars。
    All string ops are UTF-8 safe (len() on unicode chars, re on str).
    用于 hold/grow 长记忆分层存储。
    """
    if not content or not content.strip():
        return []
    text = content.strip()
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    # 1. 优先按段落（\n\n 或连续空白行）切
    paragraphs = re.split(r'\n\s*\n+', text)
    current = ""

    def flush():
        nonlocal current
        if current.strip():
            chunks.append(current.strip())
        current = ""

    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        if len(current) + (2 if current else 0) + len(para) <= max_chars:
            current = (current + "\n\n" + para) if current else para
        elif len(para) <= max_chars:
            flush()
            current = para
        else:
            # 单段超长：按句子/标点切
            flush()
            # 保留分隔符的句子切分（中文。！？ + 英文 . ! ?）
            sentences = re.findall(r'[^。！？.!?]+[。！？.!?]?', para)
            if not sentences:
                sentences = [para]
            for sent in sentences:
                sent = sent.strip()
                if not sent:
                    continue
                if len(current) + len(sent) + 1 <= max_chars:
                    current = (current + " " + sent) if current else sent
                else:
                    flush()
                    current = sent
                    # 单个句子仍超长 → 硬切（保安全）
                    while len(current) > max_chars:
                        chunks.append(current[:max_chars])
                        current = current[max_chars:]
    flush()

    # 最终安全兜底：任何残留超长片段强制等长切（极少发生）
    final: list[str] = []
    for ch in chunks:
        if len(ch) <= max_chars:
            final.append(ch)
        else:
            for i in range(0, len(ch), max_chars):
                final.append(ch[i:i+max_chars])
    return final


def is_news_domain(meta: dict) -> bool:
    """
    Phase 6 helper: return True if the bucket's domain list contains "news"
    (case-insensitive, handles str or list, used to exclude external knowledge
    from personal recall/sleep/breath-surfacing flows).
    """
    if not isinstance(meta, dict):
        return False
    d = meta.get("domain") or []
    if isinstance(d, str):
        d = [d]
    lowered = [str(x).strip().lower() for x in d if x]
    return "news" in lowered


# ============================================================
# Phase 7: Retrieval helpers (BM25 + fusion + recency + context augment)
# 检索优化辅助：纯函数，便于测试与复用。无副作用。
# ============================================================

import math
import re
from collections import Counter
from datetime import datetime
from typing import Any, Literal

_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_CHAR_RE = re.compile(r"[a-zA-Z]")
_EN_WORD_RE = re.compile(r"[a-zA-Z0-9']+")


def detect_text_language(
    text: str,
    *,
    default: Literal["zh", "en"] = "zh",
) -> Literal["zh", "en"]:
    """
    Lightweight zh/en detection via CJK vs Latin character ratio.
    Defaults to zh for empty or ambiguous mixed text (backward compatible).
    """
    if not text or not str(text).strip():
        return default
    cjk = len(_CJK_CHAR_RE.findall(text))
    latin = len(_LATIN_CHAR_RE.findall(text))
    total = cjk + latin
    if total == 0:
        return default
    if cjk == 0 and latin > 0:
        return "en"
    if latin == 0 and cjk > 0:
        return "zh"
    ratio = cjk / total
    if ratio >= 0.3:
        return "zh"
    if ratio <= 0.1:
        return "en"
    return default


def tokenize_text(text: str, lang: Literal["zh", "en"] | None = None) -> list[str]:
    """Language-aware tokenization: jieba for zh, whitespace/word regex for en."""
    s = str(text or "").lower()
    if not s.strip():
        return []
    lang = lang or detect_text_language(s)
    if lang == "en":
        return [
            w for w in _EN_WORD_RE.findall(s)
            if len(w) >= 1 and (len(w) > 1 or w.isalnum())
        ]
    try:
        import jieba  # lazy; already in requirements

        return [
            w for w in jieba.lcut(s)
            if len(w) >= 1 and (len(w) > 1 or w.isalnum())
        ]
    except Exception:
        return re.findall(r"[\w\u4e00-\u9fff]+", s)


def bucket_days_since(meta: dict) -> float:
    """Return days since last_active (or created), fallback 30d."""
    return _safe_days_since(meta)


def within_max_idle_days(meta: dict, max_days: float | None) -> bool:
    """True if memory is within max_idle_days (or limit disabled)."""
    if max_days is None or max_days <= 0:
        return True
    if not isinstance(meta, dict):
        return False
    return _safe_days_since(meta) <= float(max_days)


def _safe_days_since(meta: dict) -> float:
    """Return days since last_active (or created), fallback 30d."""
    if not isinstance(meta, dict):
        return 30.0
    ts = meta.get("last_active") or meta.get("created", "")
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return max(0.0, (datetime.now(dt.tzinfo) - dt).total_seconds() / 86400.0)
    except Exception:
        return 30.0


def recency_multiplier(days: float, gamma: float = 0.1) -> float:
    """1 + exp(-gamma * days) — recent memories get bonus >1.0."""
    if gamma <= 0:
        return 1.0
    bonus = math.exp(-gamma * max(0.0, days))
    return 1.0 + bonus


def fuse_scores(bm25_score: float, cosine_score: float, alpha: float = 0.3) -> float:
    """Weighted fusion per Phase 7 spec."""
    a = max(0.0, min(1.0, float(alpha)))
    b = max(0.0, float(bm25_score or 0.0))
    c = max(0.0, float(cosine_score or 0.0))
    return a * b + (1.0 - a) * c


def get_recent_context_turns(buffer: list[str] | None, n: int = 3) -> str:
    """Return last n turns joined for query augmentation."""
    if not buffer:
        return ""
    recent = [str(t).strip() for t in buffer[-max(1, int(n)):] if str(t).strip()]
    return " ".join(recent)


def augment_query_with_context(
    query: str,
    buffer: list[str] | None,
    n: int = 3,
    context_weight: float = 0.3,
) -> str:
    """
    Append recent context turns to main query.
    context_weight (0~1) hints lower influence for appended part (we simply concat;
    caller can use it to truncate snippet length or scale in future scoring).
    """
    q = (query or "").strip()
    if not q:
        return ""
    ctx = get_recent_context_turns(buffer, n)
    if not ctx:
        return q
    # Use context_weight to limit appended length (lower weight = shorter context pull)
    max_ctx = max(50, int(400 * max(0.0, min(1.0, context_weight))))
    ctx_short = ctx[:max_ctx]
    return f"{q} {ctx_short}".strip()


class SimpleBM25:
    """
    Lightweight BM25 (simplified, Chinese-friendly via jieba, no rank_bm25 dep).
    Corpus built on-the-fly from small bucket list (N typically < few thousand).
    Scores normalized to [0,1] by max in get_scores().
    """

    def __init__(self, docs: list[tuple[str, str]], k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.docs: list[tuple[str, str]] = docs or []
        self.doc_ids: list[str] = [d[0] for d in self.docs]
        self._tok = self._make_tokenizer()
        self._build_index()

    def _make_tokenizer(self):
        def tok(text: str) -> list[str]:
            return tokenize_text(text)
        return tok

    def _build_index(self):
        self.tf: dict[str, Counter] = {}
        self.doc_len: dict[str, int] = {}
        self.df: dict[str, int] = {}
        N = len(self.docs)
        for did, text in self.docs:
            toks = self._tok(text)
            self.tf[did] = Counter(toks)
            self.doc_len[did] = len(toks)
            for t in set(toks):
                self.df[t] = self.df.get(t, 0) + 1
        self.avg_len = (sum(self.doc_len.values()) / N) if N > 0 else 0.0
        self.idf: dict[str, float] = {}
        for t, df_val in self.df.items():
            # smoothed IDF
            self.idf[t] = math.log((N - df_val + 0.5) / (df_val + 0.5) + 1.0)

    def score(self, query: str, doc_id: str) -> float:
        if doc_id not in self.doc_len or not query:
            return 0.0
        q_toks = self._tok(query)
        if not q_toks:
            return 0.0
        dl = self.doc_len[doc_id]
        s = 0.0
        for qt in q_toks:
            if qt not in self.idf:
                continue
            tf_qt = self.tf[doc_id].get(qt, 0)
            idf_qt = self.idf[qt]
            denom = tf_qt + self.k1 * (self.b * (dl / (self.avg_len or 1.0)) + (1 - self.b))
            s += idf_qt * (tf_qt * (self.k1 + 1.0)) / (denom or 1.0)
        return s

    def get_scores(self, query: str) -> dict[str, float]:
        """Return {doc_id: score_in_[0,1]} normalized by max."""
        raw: dict[str, float] = {}
        mx = 0.0
        for did in self.doc_ids:
            val = self.score(query, did)
            raw[did] = val
            if val > mx:
                mx = val
        if mx <= 0:
            return {did: 0.0 for did in self.doc_ids}
        return {did: (raw[did] / mx) for did in self.doc_ids}


def compute_bm25_scores(query: str, buckets: list[dict]) -> dict[str, float]:
    """Build corpus from buckets (name+domain+tags+content head) and return normalized BM25."""
    if not buckets:
        return {}
    docs: list[tuple[str, str]] = []
    for b in buckets:
        meta = b.get("metadata", {}) or {}
        text_parts = [
            str(meta.get("name", "")),
            " ".join(meta.get("domain", []) or []),
            " ".join(meta.get("tags", []) or []),
            str(b.get("content", ""))[:1500],
        ]
        full = " ".join(p for p in text_parts if p)
        docs.append((b.get("id", ""), full))
    bm = SimpleBM25(docs)
    return bm.get_scores(query or "")


def compute_bm25_scores_v2(
    query: str,
    cards: list[dict],
) -> dict[str, float]:
    """v3: Build corpus from CardStore card dicts.

    Fields used: title, category, keywords[], summary + excerpt.
    Maps: title->name, category->domain (single), keywords->tags, summary+excerpt->content.
    """
    if not cards:
        return {}
    docs: list[tuple[str, str]] = []
    for c in cards:
        text_parts = [
            str(c.get("title", "")),
            str(c.get("category", "")),
            " ".join(c.get("keywords", []) or []),
            str(c.get("summary", "") or "") + " " + str(c.get("excerpt", "") or ""),
        ]
        full = " ".join(p[:1500] for p in text_parts if p)
        docs.append((str(c.get("id", c.get("summary_id", ""))), full))
    bm = SimpleBM25(docs)
    return bm.get_scores(query or "")


def compute_retrieval_scores(
    query: str,
    buckets: list[dict],
    cosine_map: dict[str, float] | None = None,
    alpha: float = 0.3,
    gamma: float = 0.1,
) -> dict[str, float]:
    """Phase 7 core: for each bucket compute fused(bm25, cosine) * recency_multiplier.
    Returns {bucket_id: retrieval_score}."""
    bm25_map = compute_bm25_scores(query, buckets)
    cos_map = cosine_map or {}
    out: dict[str, float] = {}
    for b in buckets:
        bid = b.get("id", "")
        bm = bm25_map.get(bid, 0.0)
        co = float(cos_map.get(bid, 0.0))
        fused = fuse_scores(bm, co, alpha)
        days = _safe_days_since(b.get("metadata", {}))
        rec = recency_multiplier(days, gamma)
        out[bid] = fused * rec
    return out


def compute_retrieval_scores_v2(
    query: str,
    cards: list[dict],
    cosine_map: dict[str, float] | None = None,
    alpha: float = 0.3,
    gamma: float = 0.1,
) -> dict[str, float]:
    """v3: Retrieval scoring for CardStore card dicts.
    Uses title+category+keywords+summary+excerpt for BM25.
    Uses card.timestamp for recency (not last_active)."""
    from datetime import datetime
    bm25_map = compute_bm25_scores_v2(query, cards)
    cos_map = cosine_map or {}
    out: dict[str, float] = {}
    for c in cards:
        cid = str(c.get("id", c.get("summary_id", "")))
        bm = bm25_map.get(cid, 0.0)
        co = float(cos_map.get(cid, 0.0))
        fused = fuse_scores(bm, co, alpha)
        ts = c.get("timestamp")
        days = 30.0
        if ts:
            try:
                if isinstance(ts, str):
                    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                else:
                    dt = ts
                days = max(0.0, (datetime.now() - dt.replace(tzinfo=None)).total_seconds() / 86400.0)
            except Exception:
                pass
        rec = recency_multiplier(days, gamma)
        out[cid] = fused * rec
    return out
