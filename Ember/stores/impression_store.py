# ============================================================
# Module: Impression Store (impression_store.py)
# 印象记忆 / 用户画像存储
#
# 每个 user_id 一条记录。由学习层周期触发 LLM 提取更新。
# 存储用户稳定属性、技术画像、项目状态、待办。
#
# 对应架构文档 §2.3 ImpressionMemory + MemoryStore.getImpression/updateImpression
# ============================================================

from __future__ import annotations

import json
import logging
import os
import sqlite3
from datetime import datetime
from typing import Optional

from ember_types import (
    ImpressionMemory,
    ProjectState,
    TodoItem,
    CommunicationStyle,
)

logger = logging.getLogger("ember.impressions")

SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")


class ImpressionStore:
    """印象记忆 CRUD（用户画像）。"""

    def __init__(self, config: dict):
        storage_cfg = config.get("storage", {})
        impressions_cfg = config.get("impressions", {})

        self.db_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            storage_cfg.get("sqlite_db", "cognitive/cognitive.db"),
        )
        self.file_dir = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            impressions_cfg.get("file_dir", "cognitive/impressions"),
        )
        self.max_todos = int(impressions_cfg.get("max_todos", 5))

        os.makedirs(self.file_dir, exist_ok=True)
        self._init_db()
        self._ensure_schema()

    def _init_db(self) -> None:
        """首次运行时执行 schema.sql 建表（CREATE TABLE IF NOT EXISTS）。"""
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
        except Exception as e:
            logger.warning(f"ImpressionStore: db init failed: {e}")

    def _ensure_schema(self) -> None:
        """确保 impressions 表包含新增的生活事实列（轻量 migration）。

        schema.sql 用 CREATE TABLE IF NOT EXISTS，对已存在的旧表不会加列；
        这里逐列检查，缺则 ALTER TABLE ADD COLUMN，兼容旧库。
        """
        cols = {
            "name": "TEXT",
            "age": "TEXT",
            "gender": "TEXT",
            "residence": "TEXT",
            "relationships_json": "TEXT NOT NULL DEFAULT '[]'",
            "pets_json": "TEXT NOT NULL DEFAULT '[]'",
            "content": "TEXT",
        }
        try:
            conn = self._conn()
            existing = {
                row["name"] for row in conn.execute("PRAGMA table_info(impressions)").fetchall()
            }
            for col, decl in cols.items():
                if col not in existing:
                    conn.execute(f"ALTER TABLE impressions ADD COLUMN {col} {decl}")
            conn.commit()
            conn.close()
        except Exception as e:
            logger.warning(f"ImpressionStore: schema migration skipped: {e}")

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _file_path(self, user_id: str) -> str:
        safe = str(user_id).replace("/", "_").replace("\\", "_")
        return os.path.join(self.file_dir, f"{safe}.json")

    def _write_json_file(self, imp: ImpressionMemory) -> None:
        try:
            with open(self._file_path(imp.user_id), "w", encoding="utf-8") as f:
                json.dump(imp.to_dict(), f, ensure_ascii=False, indent=2)
        except OSError as e:
            logger.error(f"ImpressionStore: write json failed {imp.user_id}: {e}")

    def _read_json_file(self, user_id: str) -> Optional[dict]:
        path = self._file_path(user_id)
        if not os.path.isfile(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"ImpressionStore: read json failed {user_id}: {e}")
            return None

    # ── DB ↔ Python ──────────────────────────────────────────

    @staticmethod
    def _row_to_impression(row: sqlite3.Row) -> ImpressionMemory:
        project = None
        if row["project_name"]:
            project = ProjectState(
                name=row["project_name"],
                focus=row["project_focus"],
                last_mentioned=(
                    datetime.fromisoformat(row["project_last_mentioned"])
                    if row["project_last_mentioned"]
                    else datetime.now()
                ),
            )

        todos_raw = json.loads(row["pending_todos_json"] or "[]")
        todos = [TodoItem.from_dict(t) for t in todos_raw]

        return ImpressionMemory(
            user_id=row["user_id"],
            name=row["name"],
            age=row["age"],
            gender=row["gender"],
            occupation=row["occupation"],
            residence=row["residence"],
            relationships=json.loads(row["relationships_json"] or "[]"),
            pets=json.loads(row["pets_json"] or "[]"),
            communication_style=row["communication_style"],
            core_values=json.loads(row["core_values_json"] or "[]"),
            recurring_topics=json.loads(row["recurring_topics_json"] or "[]"),
            content=row["content"],
            tech_stack=json.loads(row["tech_stack_json"] or "[]"),
            experience_level=row["experience_level"],
            current_project=project,
            pending_todos=todos,
            last_updated=datetime.fromisoformat(row["last_updated"]),
            confidence_scores=json.loads(row["confidence_scores_json"] or "{}"),
        )

    # ── CRUD ─────────────────────────────────────────────────

    async def get_impression(self, user_id: str) -> Optional[ImpressionMemory]:
        """获取用户画像。先查 SQLite，再查 JSON 文件。"""
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT * FROM impressions WHERE user_id = ?", (user_id,)
            ).fetchone()
            if row:
                return self._row_to_impression(row)
        except Exception as e:
            logger.warning(f"ImpressionStore: get db failed: {e}")
        finally:
            conn.close()

        data = self._read_json_file(user_id)
        if data:
            return ImpressionMemory.from_dict(data)
        return None

    async def update_impression(
        self,
        user_id: str,
        data: dict,
    ) -> ImpressionMemory:
        """
        增量更新用户画像。data 中的字段覆盖现有值，未传字段保持不变。
        返回更新后的完整画像。
        （对应架构文档 updateImpression）
        """
        existing = await self.get_impression(user_id)
        if existing:
            imp = existing
        else:
            imp = ImpressionMemory(user_id=user_id)

        # 逐字段更新（只改传入的）
        if "name" in data:
            imp.name = data["name"]
        if "age" in data:
            imp.age = data["age"]
        if "gender" in data:
            imp.gender = data["gender"]
        if "occupation" in data:
            imp.occupation = data["occupation"]
        if "residence" in data:
            imp.residence = data["residence"]
        if "relationships" in data:
            imp.relationships = list(data["relationships"]) if data["relationships"] else imp.relationships
        if "pets" in data:
            imp.pets = list(data["pets"]) if data["pets"] else imp.pets
        if "content" in data:
            imp.content = data["content"]
        if "communication_style" in data:
            val = data["communication_style"]
            imp.communication_style = val if val in ("direct", "detailed", "casual", "formal") else imp.communication_style
        if "core_values" in data:
            imp.core_values = list(data["core_values"]) if data["core_values"] else imp.core_values
        if "recurring_topics" in data:
            imp.recurring_topics = list(data["recurring_topics"]) if data["recurring_topics"] else imp.recurring_topics
        if "tech_stack" in data:
            imp.tech_stack = list(data["tech_stack"]) if data["tech_stack"] else imp.tech_stack
        if "experience_level" in data:
            imp.experience_level = data["experience_level"]
        if "current_project" in data:
            cp = data["current_project"]
            if cp and isinstance(cp, dict):
                imp.current_project = ProjectState.from_dict(cp)
            elif cp is None:
                imp.current_project = None
        if "pending_todos" in data:
            todos = data["pending_todos"]
            if todos is None:
                imp.pending_todos = []
            elif isinstance(todos, list):
                imp.pending_todos = [
                    TodoItem.from_dict(t) if isinstance(t, dict) else t
                    for t in todos[:self.max_todos]
                ]
        if "confidence_scores" in data:
            imp.confidence_scores = dict(data["confidence_scores"])

        imp.last_updated = datetime.now()
        await self._save_to_db(imp)
        self._write_json_file(imp)
        return imp

    async def _save_to_db(self, imp: ImpressionMemory) -> None:
        conn = self._conn()
        try:
            conn.execute(
                """INSERT OR REPLACE INTO impressions
                   (user_id, name, age, gender, occupation, residence,
                    relationships_json, pets_json, communication_style,
                    core_values_json, recurring_topics_json,
                    content, tech_stack_json, experience_level,
                    project_name, project_focus, project_last_mentioned,
                    pending_todos_json, confidence_scores_json, last_updated)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    imp.user_id,
                    imp.name,
                    imp.age,
                    imp.gender,
                    imp.occupation,
                    imp.residence,
                    json.dumps(imp.relationships, ensure_ascii=False),
                    json.dumps(imp.pets, ensure_ascii=False),
                    imp.communication_style,
                    json.dumps(imp.core_values, ensure_ascii=False),
                    json.dumps(imp.recurring_topics, ensure_ascii=False),
                    imp.content,
                    json.dumps(imp.tech_stack, ensure_ascii=False),
                    imp.experience_level,
                    imp.current_project.name if imp.current_project else None,
                    imp.current_project.focus if imp.current_project else None,
                    imp.current_project.last_mentioned.isoformat() if imp.current_project else None,
                    json.dumps([t.to_dict() for t in imp.pending_todos], ensure_ascii=False),
                    json.dumps(imp.confidence_scores, ensure_ascii=False),
                    imp.last_updated.isoformat(),
                ),
            )
            conn.commit()
            logger.debug(f"ImpressionStore: saved impression for {imp.user_id}")
        except Exception as e:
            logger.error(f"ImpressionStore: save failed: {e}")
            raise
        finally:
            conn.close()

    async def save_impression(self, imp: ImpressionMemory) -> ImpressionMemory:
        """全量保存一个 ImpressionMemory 对象（写入 DB + JSON）。

        供 chat_engine 等持有完整对象的调用方使用；与 update_impression
        （增量字段更新）互补。修复此前调用缺失方法导致的运行时错误。
        """
        imp.last_updated = datetime.now()
        await self._save_to_db(imp)
        self._write_json_file(imp)
        return imp

    async def add_todo(self, user_id: str, content: str, source: str = "") -> ImpressionMemory:
        """
        添加一条待办（自动去重、上限控制）。
        由学习层从对话中自动提取。
        """
        imp = await self.get_impression(user_id) or ImpressionMemory(user_id=user_id)

        # 去重：已存在相同内容的待办不重复添加
        existing_contents = {t.content for t in imp.pending_todos}
        if content.strip() and content.strip() not in existing_contents:
            imp.pending_todos.insert(0, TodoItem(
                content=content.strip(),
                source=source,
                timestamp=datetime.now(),
            ))
            # 保持上限
            imp.pending_todos = imp.pending_todos[:self.max_todos]
            imp.last_updated = datetime.now()
            await self._save_to_db(imp)
            self._write_json_file(imp)

        return imp

    async def remove_todo(self, user_id: str, content: str) -> ImpressionMemory:
        """按内容匹配移除一条待办。"""
        imp = await self.get_impression(user_id)
        if not imp:
            return ImpressionMemory(user_id=user_id)

        imp.pending_todos = [
            t for t in imp.pending_todos
            if t.content.strip() != content.strip()
        ]
        imp.last_updated = datetime.now()
        await self._save_to_db(imp)
        self._write_json_file(imp)
        return imp

    async def update_project(
        self,
        user_id: str,
        name: str | None = None,
        focus: str | None = None,
    ) -> ImpressionMemory:
        """更新当前项目状态。"""
        imp = await self.get_impression(user_id) or ImpressionMemory(user_id=user_id)

        if imp.current_project is None:
            imp.current_project = ProjectState(name=name or "", focus=focus)

        if name is not None:
            imp.current_project.name = name
        if focus is not None:
            imp.current_project.focus = focus
        imp.current_project.last_mentioned = datetime.now()
        imp.last_updated = datetime.now()

        await self._save_to_db(imp)
        self._write_json_file(imp)
        return imp

    async def profile_summary(self, user_id: str) -> dict:
        """
        返回用户画像的轻量摘要（用于注入 Prompt 上下文）。
        仅包含高确信度字段。
        """
        imp = await self.get_impression(user_id)
        if not imp:
            return {"userId": user_id, "hasProfile": False}

        # 只返回确信度 > 0.5 的字段
        summary = {"userId": user_id, "hasProfile": True}

        def _confident(key: str, threshold: float = 0.5) -> bool:
            return imp.confidence_scores.get(key, 1.0) >= threshold

        if imp.name and _confident("name"):
            summary["name"] = imp.name
        if imp.age and _confident("age"):
            summary["age"] = imp.age
        if imp.gender and _confident("gender"):
            summary["gender"] = imp.gender
        if imp.occupation and _confident("occupation"):
            summary["occupation"] = imp.occupation
        if imp.residence and _confident("residence"):
            summary["residence"] = imp.residence
        if imp.relationships:
            summary["relationships"] = imp.relationships
        if imp.pets:
            summary["pets"] = imp.pets
        if imp.content:
            summary["content"] = imp.content
        if imp.communication_style and _confident("communication_style"):
            summary["communicationStyle"] = imp.communication_style
        if imp.core_values:
            summary["coreValues"] = imp.core_values
        if imp.tech_stack and _confident("tech_stack"):
            summary["techStack"] = imp.tech_stack
        if imp.current_project and imp.current_project.name:
            summary["currentProject"] = imp.current_project.to_dict()
        if imp.pending_todos:
            summary["pendingTodos"] = [t.content for t in imp.pending_todos[:3]]

        return summary
