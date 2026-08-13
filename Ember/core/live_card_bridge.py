# Live Card Bridge — bridges live_chain to card_store for real-time card visibility.
# Detects semantic boundaries (topic shift + char length), not fixed-interval slicing.
import logging, re, uuid
from datetime import datetime
from typing import Any, TYPE_CHECKING
from card_store import CardStore, LabelIndexStore, VALID_CATEGORIES
from chain_store import ChainStore, chain_memory_group_id
from memory_match import extract_keywords
from memory_group_store import group_is_immutable

if TYPE_CHECKING:
    from ember_embedding import EmberEmbeddingStore

logger = logging.getLogger("ember.live_bridge")

# Accumulator state must survive per-request LiveCardBridge instances (one bridge
# is constructed after each chat turn in ChatEngine.stream_reply).
_SLICE_STATE: dict[str, dict] = {}


def clear_state(conv_id: str) -> None:
    """Remove live-slice accumulator for a conversation (e.g. after delete)."""
    if conv_id:
        _SLICE_STATE.pop(str(conv_id), None)

_CATEGORY_MAP = {
    "personal": "个人记忆",
    "technical": "技术记忆",
    "work": "工作记忆",
    "opinion": "工作记忆",
    "project": "工作记忆",
    "uncategorized": "未分类",
}

TOPIC_SEEDS = {
    "personal": ["感觉", "喜欢", "记得", "之前", "朋友", "家人",
                 "妈妈", "爸爸", "开心", "难过", "想念", "爱",
                 "情绪", "心情", "累", "困", "饿", "家里", "回忆"],
    "technical": ["代码", "bug", "部署", "API", "数据", "设计", "前端",
                  "后端", "架构", "性能", "测试", "重构", "优化",
                  "接口", "数据库", "服务", "配置", "环境", "编译", "调试",
                  "算法", "模型", "协议", "框架", "库", "类型", "实现"],
    "work": ["项目", "进度", "完成", "开始", "目标", "计划", "任务",
             "需求", "截止", "交付", "版本", "迭代", "发布",
             "觉得", "应该", "建议", "想法", "对比", "选择", "决定",
             "考虑", "推荐", "方案", "会议", "协作", "排期", "复盘"],
}

def _detect_boundary(acc_kw, cur_kw, cur_chars, max_chars=3000, overlap=3):
    if cur_chars >= max_chars:
        return True, "len:" + str(cur_chars)
    common = acc_kw & cur_kw
    if len(acc_kw) >= 5 and len(common) < overlap:
        return True, "shift:" + str(len(common)) + "/" + str(len(cur_kw))
    return False, ""

def _classify_category(keywords):
    scores = {}
    for cat, seeds in TOPIC_SEEDS.items():
        hit = len(keywords & set(seeds))
        if hit:
            scores[cat] = hit
    return max(scores, key=scores.get) if scores else "uncategorized"


class LiveCardBridge:
    """Call check_and_slice() after each chat turn to auto-slice live_chain -> cards."""

    def __init__(self, config=None, *, ember_embedding: "EmberEmbeddingStore | None" = None):
        self.config = config or {}
        self.ember_embedding = ember_embedding
        surf = self.config.get("surfacing", {}) or {}
        self.max_chars = int(surf.get("live_slice_max_chars", 3000))
        self.keep_recent = int(surf.get("live_slice_keep_recent", 2))
        self.enabled = bool(surf.get("live_slice_enabled", True))

    def _get_state(self, conv_id):
        if conv_id not in _SLICE_STATE:
            _SLICE_STATE[conv_id] = {
                "acc_kw": set(), "acc_chars": 0,
                "start_idx": None, "last_card": None,
            }
        return _SLICE_STATE[conv_id]

    async def check_and_slice(
        self, conv_id, chain_id, turn_text, turn_index,
        memory_group_id=None,
    ):
        if not self.enabled or not chain_id or not turn_text.strip():
            return None
        st = self._get_state(conv_id)
        chain_store = ChainStore(self.config)
        card_store = CardStore(self.config)

        cur_kw = set(kw for kw in extract_keywords(turn_text) if len(kw) >= 2)
        acc = st["acc_kw"]
        if st["start_idx"] is None:
            st["start_idx"] = turn_index
        acc.update(cur_kw)
        st["acc_chars"] += len(turn_text)

        should, reason = _detect_boundary(acc, cur_kw, st["acc_chars"], self.max_chars)
        if not should:
            return None

        chain = chain_store.get(chain_id)
        if not chain:
            return None
        mg_id_resolved = memory_group_id or chain_memory_group_id(chain)
        if mg_id_resolved and group_is_immutable(mg_id_resolved):
            logger.info(
                "live_slice skipped conv=%s chain=%s group=%s locked",
                conv_id[:12], chain_id[:12], mg_id_resolved,
            )
            return None
        all_nodes = list(chain.get("nodes") or [])
        si = st["start_idx"]
        se = max(si, turn_index - self.keep_recent)
        if se <= si:
            return None

        nodes = [n for n in all_nodes if si <= int(n.get("index", 0)) <= se]
        if len(nodes) < 2:
            return None

        body = chain_store.format_nodes_list(chain_id, nodes, max_chars=2000)
        title = self._title(nodes)
        category = _CATEGORY_MAP.get(_classify_category(acc), "未分类")
        cid = "card_" + uuid.uuid4().hex[:12]
        sg = "live:" + conv_id
        prev = st["last_card"]
        # Keep summary short; full dialogue belongs in excerpt (detail body).
        summary = title
        if body:
            first_line = next(
                (ln.strip() for ln in body.splitlines()
                 if ln.strip() and not ln.strip().startswith("[")),
                "",
            )
            if first_line:
                summary = first_line[:120]

        card = {
            "id": cid, "title": title, "summary": summary, "excerpt": body,
            "content": body,
            "category": category, "segment_group": sg,
            "segment_index": len(card_store.cards_in_group(sg)) + 1,
            "segment_total": 0, "node_start": si, "node_end": se,
            "chain_id": chain_id, "topic_labels": list(acc)[:8],
            "memory_group_id": mg_id_resolved,
            "prev_card_id": prev, "next_card_id": None,
        }
        saved = card_store.save(card)

        if self.ember_embedding:
            try:
                title = str(card.get("title") or "")
                summary = str(card.get("summary") or "")
                labels = ", ".join(str(l) for l in (card.get("topic_labels") or []))
                text = f"{title}\n{summary}\n{labels}"
                ok = await self.ember_embedding.generate_and_store(saved, "card", text)
                if not ok:
                    logger.warning("card embedding failed for %s", saved)
            except Exception as e:
                logger.warning("card embedding failed for %s: %s", saved, e)

        if prev:
            pc = card_store.get(prev)
            if pc:
                pc["next_card_id"] = saved
                card_store.save(pc)

        label_store = LabelIndexStore(self.config)
        for kw in list(acc)[:5]:
            slug = re.sub(r"[^\w\u4e00-\u9fff]", "", kw).strip().lower()
            if slug and len(slug) >= 2:
                lb = label_store.get(slug) or {"name": kw, "schema_version": "label-index-v1", "card_ids": []}
                if saved not in lb.get("card_ids", []):
                    lb.setdefault("card_ids", []).append(saved)
                    label_store.save(slug, lb)

        st["acc_kw"] = set()
        st["acc_chars"] = 0
        st["start_idx"] = se + 1
        st["last_card"] = saved
        logger.info("live_slice conv=%s card=%s nodes=%d-%d %s", conv_id[:12], saved[:16], si, se, reason)
        return saved

    def _title(self, nodes):
        for n in nodes:
            c = (n.get("content") or "").strip()
            for marker in ("[用户]", "[User]", "[user]"):
                if marker in c:
                    rest = c.split(marker, 1)[-1].strip()
                    return rest.split("\n", 1)[0].strip()[:40] or "chat segment"
        return "chat segment"
