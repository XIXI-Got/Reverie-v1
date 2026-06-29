# ============================================================
# Module: Event Store (event_store.py)
# 事件日志存储：SQLite 索引 + JSON 文件完整记录
#
# 每条用户交互存储为一条事件。SQLite 存结构化字段（可检索），
# JSON 文件存完整记录（可导出/备份）。
#
# 对应架构文档 MemoryStore.saveEvent / getRecentEvents / searchEvents
# ============================================================

from __future__ import annotations

import json
import logging
import os
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from ripple_types import EventLogEntry, EventCategory, PerceptionOutput, DecisionOutput

logger = logging.getLogger("ripple.events")

SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")


class EventStore:
    """事件日志 CRUD。"""

    def __init__(self, config: dict):
        storage_cfg = config.get("storage", {})
        events_cfg = config.get("events", {})

        self.db_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            storage_cfg.get("sqlite_db", "cognitive/cognitive.db"),
        )
        self.file_dir = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            events_cfg.get("file_dir", "cognitive/events"),
        )
        self.max_recent = int(events_cfg.get("max_recent_in_db", 500))

        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        os.makedirs(self.file_dir, exist_ok=True)

        self._init_db()

    # ── 数据库初始化 ─────────────────────────────────────────

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_db(self) -> None:
        """首次运行时执行 schema.sql 建表。"""
        if not os.path.exists(SCHEMA_PATH):
            logger.warning(f"schema.sql not found at {SCHEMA_PATH}, skipping init")
            return
        try:
            with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
                schema_sql = f.read()
            conn = self._conn()
            conn.executescript(schema_sql)
            conn.commit()
            conn.close()
            logger.info("EventStore: database initialized")
        except Exception as e:
            logger.error(f"EventStore: db init failed: {e}")

    # ── 文件路径 ─────────────────────────────────────────────

    def _file_path(self, event_id: str) -> str:
        safe = str(event_id).replace("/", "_").replace("\\", "_")
        return os.path.join(self.file_dir, f"{safe}.json")

    def _write_json_file(self, event: EventLogEntry) -> None:
        try:
            with open(self._file_path(event.id), "w", encoding="utf-8") as f:
                json.dump(event.to_dict(), f, ensure_ascii=False, indent=2)
        except OSError as e:
            logger.error(f"EventStore: failed to write json file {event.id}: {e}")

    def _read_json_file(self, event_id: str) -> Optional[dict]:
        path = self._file_path(event_id)
        if not os.path.isfile(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"EventStore: failed to read json file {event_id}: {e}")
            return None

    # ── DB ↔ Python 对象映射 ─────────────────────────────────

    @staticmethod
    def _row_to_entry(row: sqlite3.Row) -> EventLogEntry:
        perception = PerceptionOutput.from_dict(
            json.loads(row["perception_json"] or "{}")
        )
        decision = DecisionOutput.from_dict(
            json.loads(row["decision_json"] or "{}")
        )
        return EventLogEntry(
            id=row["event_id"],
            user_id=row["user_id"],
            timestamp=datetime.fromisoformat(row["timestamp"]),
            message=row["message"],
            reply=row["reply"],
            perception=perception,
            decision=decision,
            category=row["category"],
            importance=row["importance"],
        )

    # ── CRUD ─────────────────────────────────────────────────

    async def save_event(self, entry: EventLogEntry) -> str:
        """
        保存一条事件日志。如果 entry.id 为空则自动生成。
        同时写入 SQLite 和 JSON 文件。
        """
        if not entry.id:
            entry.id = uuid.uuid4().hex[:16]

        conn = self._conn()
        try:
            conn.execute(
                """INSERT OR REPLACE INTO events
                   (event_id, user_id, timestamp, category, importance,
                    message, reply, perception_json, decision_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    entry.id,
                    entry.user_id,
                    entry.timestamp.isoformat(),
                    entry.category,
                    entry.importance,
                    entry.message,
                    entry.reply,
                    json.dumps(entry.perception.to_dict(), ensure_ascii=False),
                    json.dumps(entry.decision.to_dict(), ensure_ascii=False),
                ),
            )
            conn.commit()
            logger.debug(f"EventStore: saved event {entry.id} (category={entry.category})")
        except Exception as e:
            logger.error(f"EventStore: save failed for {entry.id}: {e}")
            raise
        finally:
            conn.close()

        # JSON 文件备份（异步写，不阻塞）
        self._write_json_file(entry)

        # 定期清理超量事件（SQLite 中只保留最近 N 条）
        await self._trim_old()

        return entry.id

    async def _trim_old(self) -> None:
        """保留最近 max_recent 条事件在 SQLite 中，删除旧的（JSON 文件保留）。"""
        conn = self._conn()
        try:
            count_row = conn.execute("SELECT COUNT(*) FROM events").fetchone()
            if count_row and count_row[0] > self.max_recent:
                # 找到第 max_recent 条的时间戳，删除更早的
                row = conn.execute(
                    "SELECT timestamp FROM events ORDER BY timestamp DESC LIMIT 1 OFFSET ?",
                    (self.max_recent - 1,),
                ).fetchone()
                if row:
                    cutoff = row["timestamp"]
                    deleted = conn.execute(
                        "DELETE FROM events WHERE timestamp < ?", (cutoff,)
                    ).rowcount
                    conn.commit()
                    if deleted:
                        logger.info(f"EventStore: trimmed {deleted} old events (cutoff={cutoff})")
        except Exception as e:
            logger.warning(f"EventStore: trim failed: {e}")
        finally:
            conn.close()

    async def get_event(self, event_id: str) -> Optional[EventLogEntry]:
        """按 ID 读取单条事件。先查 SQLite，查不到再读 JSON 文件。"""
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT * FROM events WHERE event_id = ?", (event_id,)
            ).fetchone()
            if row:
                return self._row_to_entry(row)
        except Exception as e:
            logger.warning(f"EventStore: get_event db failed: {e}")
        finally:
            conn.close()

        # fallback: JSON 文件
        data = self._read_json_file(event_id)
        if data:
            return EventLogEntry.from_dict(data)
        return None

    async def get_recent_events(
        self, user_id: str, limit: int = 5
    ) -> list[EventLogEntry]:
        """获取用户最近 N 条事件。（对应架构文档 getRecentEvents）"""
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT * FROM events WHERE user_id = ? ORDER BY timestamp DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
            return [self._row_to_entry(r) for r in rows]
        except Exception as e:
            logger.warning(f"EventStore: get_recent_events failed: {e}")
            return []
        finally:
            conn.close()

    async def search_events(
        self,
        user_id: str,
        query: str,
        category: Optional[EventCategory] = None,
        limit: int = 10,
    ) -> list[EventLogEntry]:
        """
        按关键词搜索事件。
        使用 FTS5 全文索引（带 substring fallback）。
        （对应架构文档 searchEvents）
        """
        conn = self._conn()
        try:
            # 使用 FTS5 搜索
            sql = """
                SELECT e.* FROM events e
                JOIN events_fts fts ON e.rowid = fts.rowid
                WHERE e.user_id = ? AND events_fts MATCH ?
            """
            params = [user_id, self._fts_query(query)]
            if category:
                sql += " AND e.category = ?"
                params.append(category)
            sql += " ORDER BY e.importance DESC, e.timestamp DESC LIMIT ?"
            params.append(limit)

            rows = conn.execute(sql, params).fetchall()

            # FTS5 可能返回空（中文分词问题），回退到 LIKE
            if not rows and query.strip():
                like_sql = """
                    SELECT * FROM events
                    WHERE user_id = ? AND (message LIKE ? OR reply LIKE ?)
                    {cat_filter}
                    ORDER BY importance DESC, timestamp DESC LIMIT ?
                """.format(
                    cat_filter="AND category = ?" if category else "",
                )
                like_pattern = f"%{query}%"
                like_params = [user_id, like_pattern, like_pattern]
                if category:
                    like_params.insert(2, category)
                like_params.append(limit)
                rows = conn.execute(like_sql, like_params).fetchall()

            return [self._row_to_entry(r) for r in rows]
        except Exception as e:
            logger.warning(f"EventStore: search_events failed: {e}")
            return []
        finally:
            conn.close()

    @staticmethod
    def _fts_query(raw: str) -> str:
        """将用户查询转换为 FTS5 兼容格式。"""
        # 简单分词：按空格拆，每个词加 *
        tokens = raw.strip().split()
        if not tokens:
            return '""'
        return " ".join(f'"{t}"' for t in tokens)

    async def delete_event(self, event_id: str) -> bool:
        """删除事件（SQLite + JSON 文件都被删）。"""
        conn = self._conn()
        ok = False
        try:
            conn.execute("DELETE FROM events WHERE event_id = ?", (event_id,))
            conn.commit()
            ok = True
        except Exception as e:
            logger.warning(f"EventStore: delete_event failed: {e}")
        finally:
            conn.close()

        # 删除 JSON 文件
        path = self._file_path(event_id)
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError:
            pass

        return ok

    async def list_categories(
        self, user_id: str
    ) -> dict[EventCategory, int]:
        """统计用户各分类事件数量。"""
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT category, COUNT(*) as cnt FROM events WHERE user_id = ? GROUP BY category",
                (user_id,),
            ).fetchall()
            return {r["category"]: r["cnt"] for r in rows}
        except Exception as e:
            logger.warning(f"EventStore: list_categories failed: {e}")
            return {}
        finally:
            conn.close()
