# ============================================================
# Module: Summary Store (summary_store.py)
# 切片摘要卡片存储：融合原 card_store 的卡片查询能力。
#
# 每个 SummaryCard = 对话切片 → 压缩摘要 → 卡片化 → 可查询。
# 保留：topic_labels（改为 keywords）、category 筛选、时间戳排序、
#       卡片链表（prev/next）、segment_group 分组。
#
# 对应架构文档 §2.3 EventSummary + MemoryStore.searchSummaries
# ============================================================

from __future__ import annotations

import json
import logging
import os
import sqlite3
import uuid
from datetime import datetime
from typing import Optional

from ripple_types import SummaryCard, EventCategory, ensure_custom_scores_defaults

logger = logging.getLogger("ripple.summaries")

SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")


class SummaryStore:
    """切片摘要卡片 CRUD + 检索。"""

    def __init__(self, config: dict):
        storage_cfg = config.get("storage", {})
        summaries_cfg = config.get("summaries", {})

        self.db_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            storage_cfg.get("sqlite_db", "cognitive/cognitive.db"),
        )
        self.file_dir = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            summaries_cfg.get("file_dir", "cognitive/summaries"),
        )
        self.max_nodes_per_card = int(summaries_cfg.get("max_nodes_per_card", 6))
        self.auto_split_oversized = bool(summaries_cfg.get("auto_split_oversized", True))

        os.makedirs(self.file_dir, exist_ok=True)

    # ── 数据库连接 ───────────────────────────────────────────

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    # ── 文件路径 ─────────────────────────────────────────────

    def _file_path(self, summary_id: str) -> str:
        safe = str(summary_id).replace("/", "_").replace("\\", "_")
        return os.path.join(self.file_dir, f"{safe}.json")

    def _write_json_file(self, card: SummaryCard) -> None:
        try:
            with open(self._file_path(card.id), "w", encoding="utf-8") as f:
                json.dump(card.to_dict(), f, ensure_ascii=False, indent=2)
        except OSError as e:
            logger.error(f"SummaryStore: write json failed {card.id}: {e}")

    def _read_json_file(self, summary_id: str) -> Optional[dict]:
        path = self._file_path(summary_id)
        if not os.path.isfile(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"SummaryStore: read json failed {summary_id}: {e}")
            return None

    # ── DB ↔ Python ──────────────────────────────────────────

    @staticmethod
    def _row_to_card(row: sqlite3.Row) -> SummaryCard:
        return SummaryCard(
            id=row["summary_id"],
            user_id=row["user_id"],
            chain_id=row["chain_id"],
            timestamp=datetime.fromisoformat(row["timestamp"]),
            title=row["title"],
            summary=row["summary_text"],
            excerpt=row["excerpt"],
            category=row["category"],
            keywords=json.loads(row["keywords_json"] or "[]"),
            node_start=row["node_start"],
            node_end=row["node_end"],
            segment_group=row["segment_group"],
            segment_index=row["segment_index"],
            segment_total=row["segment_total"],
            importance=row["importance"],
            prev_card_id=row["prev_card_id"],
            next_card_id=row["next_card_id"],
            source_event_ids=json.loads(row["source_event_ids_json"] or "[]"),
            created_tick=row["created_tick"],
            score=row["score"],
            custom_scores=ensure_custom_scores_defaults(
                json.loads(row["custom_scores_json"] or "{}")
            ),
        )

    # ── CRUD ─────────────────────────────────────────────────

    async def save_summary(self, card: SummaryCard) -> str:
        """
        保存或更新一张切片卡片。ID 为空时自动生成。
        同时维护关键词倒排索引。
        """
        if not card.id:
            card.id = uuid.uuid4().hex[:16]

        keywords_json = json.dumps(card.keywords, ensure_ascii=False)
        source_ids_json = json.dumps(card.source_event_ids, ensure_ascii=False)
        custom_scores_json = json.dumps(
            ensure_custom_scores_defaults(card.custom_scores),
            ensure_ascii=False,
        )

        conn = self._conn()
        try:
            # 主表 upsert
            conn.execute(
                """INSERT OR REPLACE INTO summaries
                   (summary_id, user_id, chain_id, timestamp, title, summary_text, excerpt,
                    category, keywords_json,
                    node_start, node_end, segment_group, segment_index, segment_total,
                    importance, prev_card_id, next_card_id, source_event_ids_json,
                    created_tick, score, custom_scores_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    card.id, card.user_id, card.chain_id, card.timestamp.isoformat(),
                    card.title, card.summary, card.excerpt,
                    card.category, keywords_json,
                    card.node_start, card.node_end, card.segment_group,
                    card.segment_index, card.segment_total,
                    card.importance, card.prev_card_id, card.next_card_id,
                    source_ids_json, card.created_tick, card.score,
                    custom_scores_json,
                ),
            )

            # 关键词倒排：先删后插
            conn.execute("DELETE FROM summary_keywords WHERE summary_id = ?", (card.id,))
            for kw in card.keywords:
                if kw.strip():
                    conn.execute(
                        "INSERT OR IGNORE INTO summary_keywords (keyword, summary_id) VALUES (?, ?)",
                        (kw.strip(), card.id),
                    )

            conn.commit()
            logger.debug(f"SummaryStore: saved card {card.id} ({len(card.keywords)} keywords)")
        except Exception as e:
            logger.error(f"SummaryStore: save failed {card.id}: {e}")
            raise
        finally:
            conn.close()

        self._write_json_file(card)
        return card.id

    async def get_summary(self, summary_id: str) -> Optional[SummaryCard]:
        """按 ID 读取单张卡片。"""
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT * FROM summaries WHERE summary_id = ?", (summary_id,)
            ).fetchone()
            if row:
                return self._row_to_card(row)
        except Exception as e:
            logger.warning(f"SummaryStore: get_summary db failed: {e}")
        finally:
            conn.close()

        data = self._read_json_file(summary_id)
        if data:
            return SummaryCard.from_dict(data)
        return None

    async def search_summaries(
        self,
        user_id: str,
        query: str,
        category: Optional[EventCategory] = None,
        limit: int = 10,
    ) -> list[SummaryCard]:
        """
        按关键词搜索摘要卡片。
        优先使用关键词倒排索引，其次 FTS5，最后 LIKE fallback。
        （对应架构文档 searchSummaries）
        """
        conn = self._conn()
        try:
            results: list[SummaryCard] = []
            seen: set[str] = set()

            # 1. 优先：关键词倒排索引精确匹配
            kw_rows = conn.execute(
                """SELECT DISTINCT s.* FROM summaries s
                   JOIN summary_keywords sk ON s.summary_id = sk.summary_id
                   WHERE s.user_id = ? AND sk.keyword LIKE ?
                   {cat_filter}
                   ORDER BY s.importance DESC, s.timestamp DESC
                   LIMIT ?""".format(
                    cat_filter="AND s.category = ?" if category else "",
                ),
                [user_id, f"%{query}%"] + ([category] if category else []) + [limit],
            ).fetchall()
            for r in kw_rows:
                if r["summary_id"] not in seen:
                    seen.add(r["summary_id"])
                    results.append(self._row_to_card(r))

            # 2. FTS5 全文搜索补充
            if len(results) < limit:
                fts_sql = """
                    SELECT s.* FROM summaries s
                    JOIN summaries_fts fts ON s.rowid = fts.rowid
                    WHERE s.user_id = ? AND summaries_fts MATCH ?
                    {cat_filter}
                    ORDER BY s.importance DESC, s.timestamp DESC
                    LIMIT ?
                """.format(
                    cat_filter="AND s.category = ?" if category else "",
                )
                fts_query = self._fts_query(query)
                params = [user_id, fts_query]
                if category:
                    params.insert(2, category)
                params.append(limit - len(results))
                fts_rows = conn.execute(fts_sql, params).fetchall()
                for r in fts_rows:
                    if r["summary_id"] not in seen:
                        seen.add(r["summary_id"])
                        results.append(self._row_to_card(r))

            # 3. LIKE fallback
            if not results and query.strip():
                like_sql = """
                    SELECT * FROM summaries
                    WHERE user_id = ?
                      AND (title LIKE ? OR summary_text LIKE ? OR excerpt LIKE ?)
                    {cat_filter}
                    ORDER BY importance DESC, timestamp DESC
                    LIMIT ?
                """.format(
                    cat_filter="AND category = ?" if category else "",
                )
                pattern = f"%{query}%"
                like_params = [user_id, pattern, pattern, pattern]
                if category:
                    like_params.insert(3, category)
                like_params.append(limit)
                for r in conn.execute(like_sql, like_params).fetchall():
                    if r["summary_id"] not in seen:
                        seen.add(r["summary_id"])
                        results.append(self._row_to_card(r))

            return results[:limit]

        except Exception as e:
            logger.warning(f"SummaryStore: search_summaries failed: {e}")
            return []
        finally:
            conn.close()

    @staticmethod
    def _fts_query(raw: str) -> str:
        tokens = raw.strip().split()
        if not tokens:
            return '""'
        return " ".join(f'"{t}"' for t in tokens)

    async def delete_summary(self, summary_id: str) -> bool:
        """删除卡片（同时清理关键词索引）。"""
        conn = self._conn()
        ok = False
        try:
            conn.execute("DELETE FROM summary_keywords WHERE summary_id = ?", (summary_id,))
            conn.execute("DELETE FROM summaries WHERE summary_id = ?", (summary_id,))
            conn.commit()
            ok = True
        except Exception as e:
            logger.warning(f"SummaryStore: delete failed: {e}")
        finally:
            conn.close()

        try:
            path = self._file_path(summary_id)
            if os.path.isfile(path):
                os.remove(path)
        except OSError:
            pass
        return ok

    # ── 卡片链导航 ───────────────────────────────────────────

    async def adjacent_cards(self, card_id: str) -> tuple[Optional[SummaryCard], Optional[SummaryCard]]:
        """获取前后相邻卡片（prev_card_id, next_card_id）。"""
        card = await self.get_summary(card_id)
        if not card:
            return None, None
        return (
            await self.get_summary(card.prev_card_id) if card.prev_card_id else None,
            await self.get_summary(card.next_card_id) if card.next_card_id else None,
        )

    async def cards_in_group(self, segment_group: str) -> list[SummaryCard]:
        """获取同一 segment_group 的所有卡片（按 segment_index 排序）。"""
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT * FROM summaries WHERE segment_group = ? ORDER BY segment_index ASC",
                (segment_group,),
            ).fetchall()
            return [self._row_to_card(r) for r in rows]
        except Exception as e:
            logger.warning(f"SummaryStore: cards_in_group failed: {e}")
            return []
        finally:
            conn.close()

    # ── 按关键词查询 ─────────────────────────────────────────

    async def search_by_keywords(
        self,
        user_id: str,
        keywords: list[str],
        category: Optional[EventCategory] = None,
        limit: int = 10,
        min_match: int = 1,
    ) -> list[SummaryCard]:
        """
        按关键词列表检索。min_match 控制最少匹配多少个关键词。
        用于：用户画像中的 recurring_topics 检索相关记忆。
        """
        if not keywords:
            return []

        conn = self._conn()
        try:
            placeholders = ",".join("?" for _ in keywords)
            cat_filter = "AND s.category = ?" if category else ""
            params = [user_id] + keywords

            sql = f"""
                SELECT s.*, COUNT(DISTINCT sk.keyword) as kw_match
                FROM summaries s
                JOIN summary_keywords sk ON s.summary_id = sk.summary_id
                WHERE s.user_id = ?
                  AND sk.keyword IN ({placeholders})
                  {cat_filter}
                GROUP BY s.summary_id
                HAVING kw_match >= ?
                ORDER BY s.importance DESC, s.timestamp DESC
                LIMIT ?
            """
            params = [user_id] + keywords
            if category:
                params.append(category)
            params.extend([min_match, limit])

            rows = conn.execute(sql, params).fetchall()
            return [self._row_to_card(r) for r in rows]
        except Exception as e:
            logger.warning(f"SummaryStore: search_by_keywords failed: {e}")
            return []
        finally:
            conn.close()

    # ── 按分类筛选 ───────────────────────────────────────────

    async def list_by_category(
        self,
        user_id: str,
        category: EventCategory,
        limit: int = 50,
        offset: int = 0,
    ) -> list[SummaryCard]:
        """按四分类筛选卡片（支持分页）。"""
        conn = self._conn()
        try:
            rows = conn.execute(
                """SELECT * FROM summaries
                   WHERE user_id = ? AND category = ?
                   ORDER BY score DESC, timestamp DESC
                   LIMIT ? OFFSET ?""",
                (user_id, category, limit, offset),
            ).fetchall()
            return [self._row_to_card(r) for r in rows]
        except Exception as e:
            logger.warning(f"SummaryStore: list_by_category failed: {e}")
            return []
        finally:
            conn.close()

    # ── 统计 ─────────────────────────────────────────────────

    async def stats(self, user_id: str) -> dict:
        """用户摘要卡片统计。"""
        conn = self._conn()
        try:
            total = conn.execute(
                "SELECT COUNT(*) FROM summaries WHERE user_id = ?", (user_id,)
            ).fetchone()[0]
            cat_rows = conn.execute(
                "SELECT category, COUNT(*) as cnt FROM summaries WHERE user_id = ? GROUP BY category",
                (user_id,),
            ).fetchall()
            return {
                "total": total,
                "by_category": {r["category"]: r["cnt"] for r in cat_rows},
            }
        except Exception as e:
            logger.warning(f"SummaryStore: stats failed: {e}")
            return {"total": 0, "by_category": {}}
        finally:
            conn.close()


# ── 从 topic_slicer 输出构建 SummaryCard ─────────────────────

def build_cards_from_slice(
    slice_result: dict,
    user_id: str,
    created_tick: int | None = None,
) -> list[SummaryCard]:
    """
    将 TopicSlicer.slice_chain() 的输出转换为 SummaryCard 列表。
    
    slice_result 来自 topic_slicer.py 的 slice_chain(apply=False) 返回结构。
    此函数不写库，只构建对象；由调用方决定是否 save。
    """
    cards = []
    chain_id = str(slice_result.get("chain_id", ""))
    raw_cards = slice_result.get("cards", [])

    for i, rc in enumerate(raw_cards):
        card = SummaryCard(
            user_id=user_id,
            chain_id=chain_id,
            timestamp=datetime.now(),
            title=str(rc.get("title", f"card_{i}")),
            summary=str(rc.get("summary", "")),
            excerpt=str(rc.get("excerpt", "")),
            category=rc.get("category", "personal"),
            keywords=list(dict.fromkeys(
                str(x).strip() for x in (rc.get("topic_labels", rc.get("keywords", [])))
                if str(x).strip()
            )),
            node_start=int(rc.get("node_start", 0)),
            node_end=int(rc.get("node_end", 0)),
            segment_group=str(rc.get("segment_group", f"{chain_id}:{i}")),
            segment_index=int(rc.get("segment_index", i + 1)),
            segment_total=int(rc.get("segment_total", len(raw_cards))),
            importance=float(rc.get("importance", 0.5)),
            prev_card_id=rc.get("prev_card_id"),
            next_card_id=rc.get("next_card_id"),
            source_event_ids=list(rc.get("source_event_ids", [])),
            created_tick=created_tick,
            custom_scores=rc.get("custom_scores", rc.get("customScores", {})),
        )
        cards.append(card)

    return cards
