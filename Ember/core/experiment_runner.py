# Experiment runner: drive Ember chat via internal API, not a second memory store.
from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any

from utils import atomic_json_write, load_config, now_iso

logger = logging.getLogger("ember.experiments")

_ACTIVE: dict[str, "ExperimentRun"] = {}


def _runs_root(config: dict | None = None) -> str:
    cfg = config or load_config()
    return os.path.join(cfg.get("buckets_dir", "buckets"), "derived", "experiments")


def _parse_sse(chunk: str) -> dict | None:
    text = (chunk or "").strip()
    if not text.startswith("data:"):
        return None
    payload = text[5:].strip()
    if not payload or payload == "[DONE]":
        return None
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        return None


def normalize_definition(raw: dict | None) -> dict:
    data = dict(raw or {})
    turns_in = data.get("turns") or data.get("messages") or []
    turns: list[dict] = []
    for item in turns_in:
        if isinstance(item, str):
            text = item.strip()
            if text:
                turns.append({"user": text})
        elif isinstance(item, dict):
            text = str(item.get("user") or item.get("content") or "").strip()
            if text:
                turns.append({"user": text})
    mode = str(data.get("mode") or "chat").strip().lower()
    if mode != "project":
        mode = "chat"
    return {
        "name": str(data.get("name") or "experiment").strip() or "experiment",
        "mode": mode,
        "project_id": str(data.get("project_id") or "").strip(),
        "memory_group_id": str(data.get("memory_group_id") or "").strip(),
        "pause_each_turn": bool(data.get("pause_each_turn", False)),
        "turns": turns,
    }


class ExperimentRun:
    def __init__(self, run_id: str, definition: dict, config: dict):
        self.id = run_id
        self.definition = definition
        self.config = config
        self.status = "pending"
        self.index = 0
        self.conversation_id = ""
        self.error = ""
        self.created_at = now_iso()
        self.updated_at = self.created_at
        self._pause = asyncio.Event()
        self._stop = asyncio.Event()
        self._task: asyncio.Task | None = None
        self.dir = os.path.join(_runs_root(config), run_id)
        os.makedirs(self.dir, exist_ok=True)

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "status": self.status,
            "index": self.index,
            "total": len(self.definition.get("turns") or []),
            "conversation_id": self.conversation_id,
            "name": self.definition.get("name"),
            "mode": self.definition.get("mode"),
            "project_id": self.definition.get("project_id") or "",
            "pause_each_turn": bool(self.definition.get("pause_each_turn")),
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    def _write_summary(self) -> None:
        self.updated_at = now_iso()
        atomic_json_write(os.path.join(self.dir, "summary.json"), {
            **self.summary(),
            "definition": self.definition,
        })

    def _append_transcript(self, rec: dict) -> None:
        path = os.path.join(self.dir, "transcript.jsonl")
        rec = {**rec, "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def continue_run(self) -> None:
        self._pause.set()

    def request_stop(self) -> None:
        self._stop.set()
        self._pause.set()

    async def start(self, conversation_store, chat_engine) -> None:
        if self._task and not self._task.done():
            return
        self._task = asyncio.create_task(self._loop(conversation_store, chat_engine))

    async def _loop(self, conversation_store, chat_engine) -> None:
        try:
            self.status = "running"
            self._write_summary()
            defn = self.definition
            group_ids = [defn["memory_group_id"]] if defn.get("memory_group_id") else None
            conv = await conversation_store.create(
                title=f"实验·{defn.get('name')}",
                memory_group_ids=group_ids,
                mode=defn.get("mode") or "chat",
                project_id=defn.get("project_id") or "",
            )
            self.conversation_id = conv["id"]
            self._write_summary()

            turns = list(defn.get("turns") or [])
            while self.index < len(turns):
                if self._stop.is_set():
                    self.status = "stopped"
                    self._write_summary()
                    return
                user_text = str(turns[self.index].get("user") or "")
                record = await self._run_turn(chat_engine, user_text)
                self._append_transcript(record)
                self.index += 1
                self._write_summary()
                if self._stop.is_set():
                    self.status = "stopped"
                    self._write_summary()
                    return
                if defn.get("pause_each_turn") and self.index < len(turns):
                    self.status = "paused"
                    self._pause.clear()
                    self._write_summary()
                    await self._pause.wait()
                    if self._stop.is_set():
                        self.status = "stopped"
                        self._write_summary()
                        return
                    self.status = "running"
                    self._write_summary()
            self.status = "done"
            self._write_summary()
        except Exception as e:
            logger.exception("experiment run failed %s", self.id)
            self.status = "error"
            self.error = str(e)
            self._write_summary()

    async def _run_turn(self, chat_engine, user_text: str) -> dict:
        content = ""
        tools: list[dict] = []
        timing: dict = {}
        truncated = False
        memory_hits = 0
        error = ""
        async for chunk in chat_engine.stream_reply(self.conversation_id, user_text):
            ev = _parse_sse(chunk)
            if not ev:
                continue
            kind = ev.get("type")
            if kind == "token":
                content += ev.get("content") or ""
            elif kind == "tool":
                tools.append({
                    "name": ev.get("name"),
                    "status": ev.get("status"),
                    "result": (ev.get("result") or "")[:300],
                })
            elif kind == "memory":
                memory_hits = len(ev.get("items") or [])
            elif kind == "warn":
                msg = str(ev.get("message") or "")
                if "截断" in msg or "length" in msg.lower():
                    truncated = True
            elif kind == "error":
                error = str(ev.get("error") or "error")
            elif kind == "done":
                content = ev.get("content") or content
                if ev.get("tool_actions"):
                    tools = list(ev.get("tool_actions") or tools)
                timing = dict(ev.get("timing") or {})
        return {
            "index": self.index,
            "user": user_text,
            "assistant": content,
            "tools": tools,
            "timing": timing,
            "memory_hits": memory_hits,
            "truncated": truncated,
            "error": error,
        }


def get_run(run_id: str) -> ExperimentRun | None:
    return _ACTIVE.get(run_id)


def list_runs(config: dict | None = None) -> list[dict]:
    root = _runs_root(config)
    if not os.path.isdir(root):
        return []
    out = []
    for name in sorted(os.listdir(root), reverse=True):
        path = os.path.join(root, name, "summary.json")
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                out.append(json.load(f))
        except (OSError, json.JSONDecodeError):
            continue
    return out[:50]


async def start_run(definition: dict, conversation_store, chat_engine, config: dict) -> ExperimentRun:
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
    run = ExperimentRun(run_id, normalize_definition(definition), config)
    _ACTIVE[run_id] = run
    run._write_summary()
    await run.start(conversation_store, chat_engine)
    return run
