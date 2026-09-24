# Live Card Bridge — bridges live_chain to card_store for real-time card visibility.
# Detects semantic boundaries (topic shift + char length), not fixed-interval slicing.
#
# P0-1 v2 (2026-08-14) 修复：
#   - shift 判定改为「用户话术关键词」比对（排除 assistant 回复——v1 中 assistant 回顾旧话题
#     把 cur_kw 撑大导致 shift 永不触发）；acc_kw 累积窗口仍含 user+assistant（代表卡片内容主题）
#   - 长度触发改为「节点窗口字符数」（与 _pick_slice_end 同尺度），消除轮/节点双轨错位
#   - 切片区冻结：已切片节点打 frozen 标记，live_chain._maybe_compact 不再合并/重编号它们，
#     保证卡片 node_start/node_end 与 hydration 游标稳定
#   - flush_tail：会话 clear/delete 前 + 后台兜底周期把未切尾部强制落卡（keep_recent 尾部不丢）
import logging
import uuid
from typing import TYPE_CHECKING

from card_fields import ensure_category, labels_from_text, refresh_segment_totals, title_and_summary_from_text
from card_store import CardStore
from chain_store import ChainStore, chain_memory_group_id
from live_card_annotate import placeholder_title, schedule_annotate
from memory_group_store import group_is_immutable
from memory_match import extract_keywords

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


def _detect_boundary(prev_acc_kw, cur_user_kw, window_chars, max_chars=3000, overlap=3, min_shift_chars=1200):
    """Detect slice boundary (P0-1 v2.1).

    - ``window_chars``: 当前节点窗口（start_idx..turn_index）字符数 —— 长度触发与窗口判定同尺度
    - ``overlap``: min shared keywords to keep accumulating (topic continuity).
      Lower → more sensitive topic-shift slices; higher → stickier same-topic windows.
    - shift 只比「用户话术」关键词：assistant 回复常回顾旧话题，参与比对会稀释话题分离。
    - ``min_shift_chars``: shift 触发的最小窗口字符数——同话题内用户话术常词面零重叠
      （如 跑步→晚餐→睡眠 各自独立），纯关键词比对会把"同话题不同方面"误判为话题切换；
      窗口过小时不允许 shift，避免碎片化。
    """
    if window_chars >= max_chars:
        return True, "len:" + str(window_chars)
    if (
        window_chars >= min_shift_chars
        and len(prev_acc_kw) >= 5
        and cur_user_kw
        and len(prev_acc_kw & cur_user_kw) < overlap
    ):
        return True, "shift:" + str(len(prev_acc_kw & cur_user_kw)) + "/" + str(len(cur_user_kw))
    return False, ""


class LiveCardBridge:
    """Call check_and_slice() after each chat turn to auto-slice live_chain -> cards."""

    def __init__(self, config=None, *, ember_embedding: "EmberEmbeddingStore | None" = None):
        self.config = config or {}
        self.ember_embedding = ember_embedding
        surf = self.config.get("surfacing", {}) or {}
        self.max_chars = int(surf.get("live_slice_max_chars", 3000))
        self.keep_recent = int(surf.get("live_slice_keep_recent", 2))
        # Topic-shift sensitivity: shared-kw floor; default 3 (was hardcoded).
        self.topic_overlap = max(1, int(surf.get("live_slice_topic_overlap", 3)))
        # shift 触发的最小窗口字符数（默认 max_chars 的 40%），防同话题碎片化
        self.min_shift_chars = max(600, int(surf.get("live_slice_min_shift_chars", 0) or int(self.max_chars * 0.4)))
        self.enabled = bool(surf.get("live_slice_enabled", True))

    def _get_state(self, conv_id: str) -> dict:
        if conv_id not in _SLICE_STATE:
            _SLICE_STATE[conv_id] = {
                "acc_kw": set(),
                "start_idx": None,
                "last_card": None,
                "hydrated": False,
            }
        return _SLICE_STATE[conv_id]

    def _hydrate_from_cards(self, st: dict, conv_id: str, chain_id: str, card_store: CardStore) -> None:
        """Restore slice cursor from existing live cards (survives API restart).

        Restores disk-visible cursor only: ``start_idx`` / ``last_card``.
        In-memory accumulator ``acc_kw`` is intentionally reset — it is not
        persisted. After an API restart, topic-shift triggers re-accumulate
        from zero until the next slice boundary; slice timing can therefore
        differ from a long-lived process. (P0-1 v2: frozen sliced nodes keep
        node indexes stable, so the restored ``start_idx`` stays valid.)
        """
        if st.get("hydrated"):
            return
        sg = "live:" + conv_id
        cards = [
            c for c in card_store.cards_in_group(sg)
            if not chain_id or str(c.get("chain_id") or "") in ("", chain_id)
        ]
        if not cards:
            cards = [
                c for c in card_store.list_all()
                if str(c.get("chain_id") or "") == chain_id
                and str(c.get("segment_group") or "").startswith("live:")
            ]
            cards.sort(key=lambda c: int(c.get("segment_index") or 0))
        if cards:
            last = max(cards, key=lambda c: int(c.get("node_end") or 0))
            st["start_idx"] = int(last.get("node_end") or 0) + 1
            st["last_card"] = last.get("id")
            st["acc_kw"] = set()
        st["hydrated"] = True

    def _window_end(self, start_idx: int, turn_index: int, *, force_include_current: bool) -> int:
        if force_include_current or self.keep_recent <= 0:
            return turn_index
        se = turn_index - self.keep_recent
        if se < start_idx:
            se = turn_index
        return se

    def _pick_slice_end(
        self,
        nodes: list[dict],
        start_idx: int,
        max_end: int,
        *,
        prefer_chars: int,
    ) -> int:
        if max_end < start_idx:
            return start_idx - 1
        running = 0
        chosen = start_idx
        for n in nodes:
            idx = int(n.get("index") or 0)
            if idx < start_idx:
                continue
            if idx > max_end:
                break
            running += len(str(n.get("content") or ""))
            chosen = idx
            if running >= prefer_chars:
                break
        return chosen

    async def _write_card(
        self,
        *,
        card_store: CardStore,
        chain_store: ChainStore,
        chain_id: str,
        conv_id: str,
        nodes: list[dict],
        si: int,
        se: int,
        prev_card_id: str | None,
        mg_id: str,
        project_id: str,
        reason: str,
    ) -> str | None:
        """Write a sliced card; keep full node text. Local title/summary first, LLM may overwrite."""
        window = [n for n in nodes if si <= int(n.get("index", 0)) <= se]
        if len(window) < 1:
            return None
        body = chain_store.format_nodes_list(
            chain_id, window, max_chars=None, max_node_chars=None
        )
        if not (body or "").strip():
            body = "\n\n".join(
                str(n.get("content") or "").strip() for n in window if str(n.get("content") or "").strip()
            )
        if not body.strip():
            return None

        fallback = placeholder_title(si, se)
        title, summary = title_and_summary_from_text(body, fallback=fallback)
        label_src = "\n".join(
            ln for ln in body.splitlines()
            if not ln.startswith("[链 ") and not ln.startswith("摘要:")
        )
        labels = labels_from_text(label_src or body)
        category = ensure_category("", label_src or body, labels)

        cid = "card_" + uuid.uuid4().hex[:12]
        sg = "live:" + conv_id
        group_cards = card_store.cards_in_group(sg)
        card = {
            "id": cid,
            "title": title,
            "summary": summary,
            "excerpt": body,
            "content": body,
            "category": category,
            "segment_group": sg,
            "segment_index": len(group_cards) + 1,
            "segment_total": len(group_cards) + 1,
            "node_start": si,
            "node_end": se,
            "chain_id": chain_id,
            "topic_labels": labels,
            "memory_group_id": mg_id,
            "project_id": (project_id or "").strip().lower(),
            "prev_card_id": prev_card_id,
            "next_card_id": None,
            "source": "live_slice",
            "annotate_status": "pending",
            "annotate_reason": reason,
        }
        saved = card_store.save(card)

        if prev_card_id:
            pc = card_store.get(prev_card_id)
            if pc:
                pc["next_card_id"] = saved
                card_store.save(pc)

        refresh_segment_totals(card_store, sg)

        # P0-1 v2 防漂移：冻结已切节点，阻止后续打包重编号
        try:
            chain = chain_store.get(chain_id)
            if chain and chain.get("nodes"):
                changed = False
                for n in chain["nodes"]:
                    if si <= int(n.get("index") or 0) <= se and not n.get("frozen"):
                        n["frozen"] = True
                        changed = True
                if changed:
                    chain_store.save(chain)
        except Exception as e:
            logger.warning("live_slice freeze nodes failed conv=%s: %s", conv_id[:12], e)

        logger.info(
            "live_slice conv=%s card=%s nodes=%d-%d %s pending_annotate",
            conv_id[:12], saved[:16], si, se, reason,
        )
        return saved

    async def check_and_slice(
        self,
        conv_id,
        chain_id,
        turn_text,
        turn_index,
        memory_group_id=None,
        project_id=None,
        *,
        user_text=None,
        force=False,
    ):
        """每轮对话后调用；``force=True`` 表示 flush（忽略边界判定，切尽剩余尾部）。"""
        if not self.enabled or not chain_id or not turn_text.strip():
            return None
        if turn_index <= 0 and not force:
            return None

        st = self._get_state(conv_id)
        chain_store = ChainStore(self.config)
        card_store = CardStore(self.config)
        self._hydrate_from_cards(st, conv_id, chain_id, card_store)

        # 累积窗口关键词（user+assistant，代表卡片内容主题）
        cur_kw_all = {kw for kw in extract_keywords(turn_text, config=self.config) if len(kw) >= 2}
        # shift 比对只取用户话术关键词（排除 assistant 回顾）
        cur_user_kw = {kw for kw in extract_keywords(user_text or turn_text, config=self.config) if len(kw) >= 2}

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

        nodes = list(chain.get("nodes") or [])
        if not nodes:
            return None

        si0 = int(st["start_idx"] or 1)
        window_now = [n for n in nodes if si0 <= int(n.get("index") or 0) <= turn_index]
        window_chars_now = sum(len(str(n.get("content") or "")) for n in window_now)
        prev_acc = set(st["acc_kw"])
        should, reason = _detect_boundary(
            prev_acc, cur_user_kw, window_chars_now, self.max_chars,
            overlap=self.topic_overlap, min_shift_chars=self.min_shift_chars,
        )
        st["acc_kw"].update(cur_kw_all)
        if force:
            should = True
            reason = "flush"

        last_saved = None
        saved_ids: list[str] = []
        safety = 0
        while safety < 32:
            safety += 1
            si = int(st["start_idx"] or 1)
            max_end = self._window_end(
                si, turn_index, force_include_current=(force or reason.startswith("len:")),
            )
            if max_end < si:
                break

            window_nodes = [n for n in nodes if si <= int(n.get("index", 0)) <= max_end]
            window_chars = sum(len(str(n.get("content") or "")) for n in window_nodes)
            need_len = window_chars >= self.max_chars
            need_shift = should and reason.startswith("shift:") and max_end >= si
            need_flush = should and reason == "flush"
            if not need_len and not need_shift and not need_flush:
                if window_chars < self.max_chars:
                    break
                need_len = True
                reason = f"catchup:{window_chars}"

            se = self._pick_slice_end(
                nodes, si, max_end, prefer_chars=self.max_chars,
            )
            if se < si:
                break
            slice_nodes = [n for n in nodes if si <= int(n.get("index", 0)) <= se]
            if not slice_nodes:
                break
            if len(slice_nodes) < 2 and not need_len and window_chars < self.max_chars and not need_flush:
                break

            saved = await self._write_card(
                card_store=card_store,
                chain_store=chain_store,
                chain_id=chain_id,
                conv_id=conv_id,
                nodes=nodes,
                si=si,
                se=se,
                prev_card_id=st.get("last_card"),
                mg_id=mg_id_resolved or "",
                project_id=project_id or "",
                reason=reason if should else f"catchup:{window_chars}",
            )
            if not saved:
                st["start_idx"] = se + 1
                st["acc_kw"] = set()
                break

            st["last_card"] = saved
            st["start_idx"] = se + 1
            st["acc_kw"] = set()
            last_saved = saved
            saved_ids.append(saved)
            should = False
            reason = "catchup"

            rem_end = self._window_end(st["start_idx"], turn_index, force_include_current=False)
            rem_nodes = [
                n for n in nodes
                if int(st["start_idx"]) <= int(n.get("index", 0)) <= rem_end
            ]
            rem_chars = sum(len(str(n.get("content") or "")) for n in rem_nodes)
            if rem_chars < self.max_chars:
                break

        # Layer 2: topic/length boundary closed → async LLM fill title/summary/labels.
        if saved_ids:
            schedule_annotate(
                saved_ids,
                config=self.config,
                ember_embedding=self.ember_embedding,
            )

        return last_saved


async def flush_tail(conv_id: str, config: dict | None = None) -> bool:
    """对话 clear/delete 前或兜底周期调用：把未切尾部强制落卡。

    返回是否产生了新卡。无 unsliced 尾部时 no-op。
    """
    from utils import load_config

    cfg = config or load_config()
    bridge = LiveCardBridge(cfg)
    from live_chain import LiveChainStore, chain_id_for_conv

    lc = LiveChainStore(cfg)
    chain_id = chain_id_for_conv(conv_id)
    chain = ChainStore(cfg).get(chain_id)
    if not chain or not (chain.get("nodes") or []):
        return False
    st = bridge._get_state(conv_id)
    bridge._hydrate_from_cards(st, conv_id, chain_id, CardStore(cfg))
    last_idx = int(st["start_idx"] or 1)
    tail = [n for n in chain.get("nodes") or [] if int(n.get("index") or 0) >= last_idx]
    if not tail:
        return False
    mg_id = chain_memory_group_id(chain) if chain else None
    saved = await bridge.check_and_slice(
        conv_id,
        chain_id,
        turn_text="[user] flush\n[assistant] ",
        turn_index=int((chain.get("nodes") or [])[-1].get("index") or 1),
        memory_group_id=mg_id,
        project_id=(chain.get("project_id") or ""),
        user_text="flush",
        force=True,
    )
    if saved:
        logger.info("live_slice flush conv=%s card=%s", conv_id[:12], saved[:16])
    return bool(saved)


async def flush_all_stale_tails(config: dict | None = None) -> int:
    """后台兜底：扫描所有 live 链，把存在未切尾部且最近活跃的会话 flush。

    返回 flush 的会话数（每会话一次，单轮限量防止风暴）。
    """
    from utils import load_config

    cfg = config or load_config()
    flushed = 0
    try:
        chains = ChainStore(cfg).list_all()
    except Exception as e:
        logger.warning("flush_all_stale_tails list failed: %s", e)
        return 0
    for chain in chains:
        cid = str(chain.get("id") or "")
        if not cid.startswith("live_"):
            continue
        conv_id = str(chain.get("conv_id") or "")
        if not conv_id:
            continue
        try:
            if await flush_tail(conv_id, cfg):
                flushed += 1
                if flushed >= 8:
                    break
        except Exception as e:
            logger.debug("flush_tail skipped %s: %s", conv_id[:12], e)
    if flushed:
        logger.info("flush_all_stale_tails: flushed=%d", flushed)
    return flushed
