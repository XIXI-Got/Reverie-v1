# ============================================================
# Live card LLM annotation (after slice boundary closes a card)
# 用途：实时切片标注 —— LiveCardBridge（core/live_card_bridge.py）落卡后，异步 LLM 填 title/summary/labels。
# 独立于批量切片 TopicSlicer（stores/topic_slicer.py + docs/topic_slicing_rules.md），各用各的 prompt。
#
# P0-2 异步标注状态机（2026-08-14 实现）：
#   pending (live_card_bridge 落卡) → annotating (开始标注前持久化) → done | failed | skip
#   - 防重入：annotating/done 的卡被再次调度时直接跳过
#   - failed 带 annotate_attempts；重试由 annotate_pending_for_group / backfill 触发
#   - 失败达到 live_llm_max_attempts → skip（放弃标注，保留占位字段，不存向量）
#   - 原子写入：LLM 产物校验（title/summary 非空）后一次性落盘
#   - 向量只在 done 后存；检索侧（card_surfacing.matching_cards）默认只放行 done 卡
#   - 兜底扫描：LiveAnnotateBackfill 周期跑 backfill_annotations，单次限量
# ============================================================
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, TYPE_CHECKING

from card_fields import ensure_category, labels_from_text, title_and_summary_from_text
from card_store import CardStore, LabelIndexStore, clean_topic_labels, normalize_category
from env_config import resolve_api_key
from utils import load_config

if TYPE_CHECKING:
    from ember_embedding import EmberEmbeddingStore

logger = logging.getLogger("ember.live_annotate")

_ANNOTATE_SYSTEM = """你是记忆卡片标注器。根据给定对话片段，输出 JSON（不要 markdown）：
{
  "title": "短主题≤40字，抓住用户意图，不要复读整段",
  "summary": "精炼摘要≤120字，补充关键信息，不要只重复 title",
  "category": "个人记忆|工作记忆|技术记忆",
  "topic_labels": ["人名", "某人的关系称呼", "主题词"],
  "importance": 6
}
规则：
- topic_labels 3～8 个；真人名优先；有「X的妈/母亲…」时写「X的妈妈」；禁止「用户/助手」与类别名当标签
- importance 为 1～10 的整数：长期关键个人事实（名字、生日、住址、关系、决定、承诺、偏好、健康禁忌）给 8～10；中等信息给 5～7；寒暄/过程性闲聊给 1～4
- 仅当确实无法归类时用「未分类」
- 不要输出正文原文堆砌
- 【专有值保留·硬性规则】摘要必须保留正文中的全部专有值：日期、地点、人名、数字与比率、专有名词。禁止用「最近/某天/那家店/那次」等指代替换专有值。
- 【数字复制·硬性规则】数字、日期、距离、时间成绩必须逐字从正文原文复制，禁止换算、改写、近似。
- 标题优先含实体词+事件（如「某日某地某事件」），不用「生活近况/日常温馨」类泛化标题。
"""

# 状态常量
ST_PENDING = "pending"
ST_ANNOTATING = "annotating"
ST_DONE = "done"
ST_FAILED = "failed"
ST_SKIP = "skip"
_FINAL_OK = {ST_DONE}                      # 检索/呼吸放行的终态
_TERMINAL = {ST_DONE, ST_SKIP}             # 不再尝试的终态
_RETRYABLE = {ST_PENDING, ST_FAILED}       # 可被扫描重试的状态


def _surf(config: dict | None) -> dict:
    return (config or {}).get("surfacing", {}) or {}


def _max_attempts(config: dict | None) -> int:
    return max(1, int(_surf(config).get("live_llm_max_attempts", 3) or 3))


def _backfill_limit(config: dict | None) -> int:
    return max(1, int(_surf(config).get("live_llm_backfill_limit", 8) or 8))


def _backfill_interval(config: dict | None) -> int:
    return max(60, int(_surf(config).get("live_llm_backfill_interval_min", 5) or 5) * 60)


def live_annotate_enabled(config: dict | None) -> bool:
    surf = _surf(config)
    return bool(surf.get("live_llm_annotate", True))


def card_retrievable(card: dict) -> bool:
    """检索/呼吸默认只碰 done 卡片；无状态（旧卡/导入卡）视为可检索。"""
    st = str(card.get("annotate_status") or "").strip()
    return st == "" or st in _FINAL_OK


def _annotate_model(config: dict) -> str:
    surf = _surf(config)
    name = str(surf.get("live_llm_annotate_model") or "").strip()
    if name:
        return name
    ts = config.get("topic_slicing", {}) or {}
    return str(ts.get("model") or config.get("dehydration", {}).get("model") or "deepseek-chat")


def _extract_json(text: str) -> dict:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return json.loads(text)


def placeholder_title(si: int, se: int) -> str:
    if si == se:
        return f"对话片段 · 节点{si}"
    return f"对话片段 · 节点{si}–{se}"


def _is_placeholder_title(text: str) -> bool:
    t = (text or "").strip()
    return (not t) or t.startswith("对话片段") or t.startswith("chat segment")


def _fill_local_fallback(card: dict, body: str) -> None:
    """用本地启发式补齐 title/summary/labels/category（不落盘，由调用方统一保存）。"""
    si = int(card.get("node_start") or 0)
    se = int(card.get("node_end") or 0)
    loc_title, loc_sum = title_and_summary_from_text(body, fallback=placeholder_title(si, se))
    loc_labels = labels_from_text(body)
    if _is_placeholder_title(str(card.get("title") or "")):
        card["title"] = loc_title
    if _is_placeholder_title(str(card.get("summary") or "")) or str(card.get("summary") or "") == str(card.get("title") or ""):
        card["summary"] = loc_sum
    if not (card.get("topic_labels") or []):
        card["topic_labels"] = loc_labels
    card["category"] = ensure_category(
        str(card.get("category") or ""), body, card.get("topic_labels") or []
    )


def _first_person_to_name(text: str, profile_name: str | None) -> str:
    """把「我」替换成用户名（空则「用户」）；用于 title/summary 的人称归一化。

    正文（content/excerpt）不做此替换，保持原始对话记录。
    """
    me = (str(profile_name or "").strip()) or "用户"
    return (text or "").replace("我", me)


async def annotate_card(
    card_id: str,
    *,
    config: dict | None = None,
    ember_embedding: "EmberEmbeddingStore | None" = None,
) -> bool:
    """Fill title/summary/labels/category via LLM; 状态机见模块 docstring。

    返回值表示"本轮是否产生终态推进"（done/skip），供扫描器统计。
    """
    cfg = config or load_config()
    store = CardStore(cfg)
    card = store.get(card_id)
    if not card:
        return False
    body = str(card.get("content") or card.get("excerpt") or "").strip()
    if not body:
        return False

    prev_status = str(card.get("annotate_status") or "")
    # 防重入：已在标注中 / 已完成 / 已放弃
    if prev_status == ST_ANNOTATING or prev_status in _TERMINAL:
        return False

    attempts = int(card.get("annotate_attempts") or 0)
    max_tries = _max_attempts(cfg)

    # 进入 annotating（持久化，让并发扫描器跳过）
    card["annotate_status"] = ST_ANNOTATING
    store.save(card)

    title = ""
    summary = ""
    labels: list[str] = []
    category = "未分类"
    importance = 5
    source = "local_fallback"

    api_key = resolve_api_key(cfg)
    llm_ok = False
    if api_key and live_annotate_enabled(cfg):
        try:
            from openai import AsyncOpenAI

            ts = cfg.get("topic_slicing", {}) or {}
            base_url = str(ts.get("base_url") or cfg.get("dehydration", {}).get("base_url") or "https://api.deepseek.com/v1")
            client = AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=30.0)
            # Cap body for cost; keep head+tail if long.
            payload_body = body
            if len(payload_body) > 6000:
                payload_body = payload_body[:3500] + "\n…\n" + payload_body[-2000:]
            resp = await client.chat.completions.create(
                model=_annotate_model(cfg),
                messages=[
                    {"role": "system", "content": _ANNOTATE_SYSTEM},
                    {"role": "user", "content": f"片段节点 {card.get('node_start')}–{card.get('node_end')}：\n\n{payload_body}"},
                ],
                max_tokens=400,
                temperature=0.2,
                timeout=30.0,
            )
            raw = (resp.choices[0].message.content or "") if resp.choices else ""
            parsed = _extract_json(raw)
            title = str(parsed.get("title") or "").strip()[:40]
            summary = str(parsed.get("summary") or "").strip()[:120]
            labels = clean_topic_labels(parsed.get("topic_labels") or [])
            category = normalize_category(str(parsed.get("category") or ""))
            try:
                importance = max(1, min(10, int(parsed.get("importance") or 5)))
            except (TypeError, ValueError):
                importance = 5
            # 校验：title/summary 非空才算 LLM 产物有效（原子落盘前提）
            if title and summary:
                llm_ok = True
                source = "llm"
        except Exception as e:
            logger.warning("live annotate LLM failed card=%s: %s", card_id[:16], e)

    if llm_ok:
        card["title"] = title[:40]
        card["summary"] = summary[:120]
        card["topic_labels"] = labels[:8]
        card["category"] = category
        card["importance"] = importance
        card["annotate_source"] = source
        card["annotate_status"] = ST_DONE
    else:
        attempts += 1
        card["annotate_attempts"] = attempts
        if attempts >= max_tries:
            # 失败超阈值 → skip：保留占位字段，不存向量，不被检索
            card["annotate_status"] = ST_SKIP
            card["annotate_error"] = "max_attempts_exceeded"
            logger.warning("live annotate SKIP card=%s attempts=%d", card_id[:16], attempts)
        else:
            card["annotate_status"] = ST_FAILED
            card["annotate_error"] = "llm_failed"
            logger.warning("live annotate FAILED card=%s attempts=%d/%d", card_id[:16], attempts, max_tries)

    # 本地兜底：无 LLM / 部分字段缺失时用启发式补齐（仅对最终提交生效）
    if not llm_ok:
        _fill_local_fallback(card, body)

    # ── 人称归一化：title/summary 的「我」→ 用户名（正文不变）──
    mm_cfg = cfg.get("memory_match", {}) or {}
    profile_name = mm_cfg.get("profile_name")
    if card.get("title"):
        card["title"] = _first_person_to_name(card["title"], profile_name)[:40]
    if card.get("summary"):
        card["summary"] = _first_person_to_name(card["summary"], profile_name)[:120]

    # 原子写入：最终字段 + 状态一次性落盘
    store.save(card)

    # 仅 done 后的副作用：标签索引 + 向量
    if card.get("annotate_status") == ST_DONE:
        try:
            label_store = LabelIndexStore(cfg)
            for kw in (card.get("topic_labels") or [])[:5]:
                name = str(kw or "").strip()
                if len(name) < 2:
                    continue
                lb = label_store.get(name) or {}
                ids = list(lb.get("card_ids") or [])
                if card_id not in ids:
                    ids.append(card_id)
                    label_store._write_label(str(lb.get("name") or name), ids)
        except Exception as e:
            logger.warning("live annotate label index failed: %s", e)

        if ember_embedding:
            try:
                text = f"{card.get('title') or ''}\n{card.get('summary') or ''}\n{', '.join((card.get('topic_labels') or [])[:8])}"
                await ember_embedding.generate_and_store(card_id, "card", text)
            except Exception as e:
                logger.warning("live annotate embedding failed card=%s: %s", card_id[:16], e)

    logger.info(
        "live_annotate card=%s status=%s source=%s attempts=%d cat=%s labels=%s",
        card_id[:16], card.get("annotate_status"), card.get("annotate_source"), attempts, card.get("category"), (card.get("topic_labels") or [])[:4],
    )
    return True


async def annotate_cards(
    card_ids: list[str],
    *,
    config: dict | None = None,
    ember_embedding: "EmberEmbeddingStore | None" = None,
) -> int:
    ok = 0
    for cid in card_ids:
        try:
            if await annotate_card(cid, config=config, ember_embedding=ember_embedding):
                ok += 1
        except Exception as e:
            logger.warning("annotate_card crashed card=%s: %s", str(cid)[:16], e)
    return ok


def schedule_annotate(
    card_ids: list[str],
    *,
    config: dict | None = None,
    ember_embedding: "EmberEmbeddingStore | None" = None,
) -> None:
    """Fire-and-forget annotation after a slice boundary (does not block chat)."""
    ids = [str(x) for x in card_ids if x]
    if not ids:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.warning("schedule_annotate: no running loop, skip %d cards", len(ids))
        return

    async def _run() -> None:
        try:
            # live_llm_annotate=false → annotate_card still fills via local fallback.
            await annotate_cards(ids, config=config, ember_embedding=ember_embedding)
        except Exception as e:
            logger.warning("schedule_annotate failed: %s", e)

    loop.create_task(_run())


def _collect_retryable(store: CardStore, segment_group: str, max_tries: int) -> list[dict]:
    """组内 pending / failed(attempts<max) 卡片，按 segment_index 排序。"""
    cards = [
        c for c in store.cards_in_group(segment_group)
        if str(c.get("annotate_status") or "") in _RETRYABLE
    ]
    if max_tries > 0:
        cards = [
            c for c in cards
            if int(c.get("annotate_attempts") or 0) < max_tries
        ]
    cards.sort(key=lambda c: int(c.get("segment_index") or 0))
    return cards


async def annotate_pending_for_group(
    segment_group: str,
    *,
    config: dict | None = None,
    ember_embedding: "EmberEmbeddingStore | None" = None,
    limit: int = 16,
) -> int:
    """组内兜底标注：pending + failed(attempts<max)，单次限量。"""
    cfg = config or load_config()
    store = CardStore(cfg)
    cards = _collect_retryable(store, segment_group, _max_attempts(cfg))
    ids = [str(c.get("id")) for c in cards[:limit] if c.get("id")]
    if not ids:
        return 0
    logger.info("annotate_pending_for_group group=%s pending+failed=%d limit=%d", segment_group[:24], len(cards), limit)
    return await annotate_cards(ids, config=cfg, ember_embedding=ember_embedding)


async def backfill_annotations(
    config: dict | None = None,
    *,
    ember_embedding: "EmberEmbeddingStore | None" = None,
    limit: int | None = None,
) -> dict:
    """周期兜底扫描：跨所有 live 组收集 pending/failed(attempts<max)，单次限量。

    返回 {"checked", "annotated", "skipped", "groups"} 统计。
    """
    cfg = config or load_config()
    store = CardStore(cfg)
    max_tries = _max_attempts(cfg)
    cap = limit or _backfill_limit(cfg)

    groups: dict[str, list[dict]] = {}
    try:
        all_cards = store.list_all()
    except Exception as e:
        logger.warning("backfill_annotations list_all failed: %s", e)
        return {"checked": 0, "annotated": 0, "skipped": 0, "groups": 0, "error": str(e)}

    for card in all_cards:
        sg = str(card.get("segment_group") or "")
        if not sg.startswith("live:"):
            continue
        st = str(card.get("annotate_status") or "")
        if st in _RETRYABLE and int(card.get("annotate_attempts") or 0) < max_tries:
            groups.setdefault(sg, []).append(card)

    picked: list[str] = []
    for sg in sorted(groups):
        cards = sorted(groups[sg], key=lambda c: int(c.get("segment_index") or 0))
        for c in cards:
            if len(picked) >= cap:
                break
            picked.append(str(c.get("id")))
        if len(picked) >= cap:
            break

    annotated = await annotate_cards(picked, config=cfg, ember_embedding=ember_embedding) if picked else 0
    result = {
        "checked": len(all_cards),
        "annotated": annotated,
        "skipped": len(picked) - annotated,
        "groups": len(groups),
        "picked": len(picked),
    }
    if picked:
        logger.info("backfill_annotations: %s", result)
    return result


# ── 周期兜底扫描调度器（镜像 DecayManager 的后台循环模式）────────────────

class LiveAnnotateBackfill:
    def __init__(self, config: dict | None = None):
        self.config = config or load_config()
        self._running = False
        self._task: asyncio.Task | None = None
        self._interval = _backfill_interval(self.config)
        self._limit = _backfill_limit(self.config)
        self.ember_embedding = None

    async def ensure_started(self) -> None:
        if not self._running:
            await self.start()

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._background_loop())
        logger.info("LiveAnnotateBackfill: loop started, interval=%ds limit=%d", self._interval, self._limit)

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("LiveAnnotateBackfill: loop stopped")

    async def _background_loop(self) -> None:
        while self._running:
            try:
                await asyncio.sleep(self._interval)
                if not self._running:
                    break
                await backfill_annotations(self.config, ember_embedding=self.ember_embedding, limit=self._limit)
                # P0-1 v2：兜底 flush 未切尾部（对话未删除但长尾滞留时兜住）
                try:
                    from live_card_bridge import flush_all_stale_tails

                    await flush_all_stale_tails(self.config)
                except Exception as e:
                    logger.debug("flush_all_stale_tails failed: %s", e)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("LiveAnnotateBackfill cycle failed: %s", e)


backfill_scheduler = LiveAnnotateBackfill()
