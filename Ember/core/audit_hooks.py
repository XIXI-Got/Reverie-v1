# ============================================================
# M1 snapshot hooks for write paths (snapshot-only; M3 extends).
# ============================================================

from __future__ import annotations

import asyncio
import logging
import threading

from snapshot import commit_async

logger = logging.getLogger("ember.audit")


def _schedule_commit(reason: str) -> None:
    async def _run() -> None:
        await commit_async(reason)

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_run())
    except RuntimeError:
        threading.Thread(target=lambda: asyncio.run(_run()), daemon=True).start()


async def after_bucket_write(bucket_mgr, bucket_id: str, op: str) -> None:
    try:
        await commit_async(f"bucket {op}: {bucket_id}")
    except Exception as e:
        logger.warning("Snapshot hook after bucket %s failed: %s", op, e)


async def after_bucket_delete(bucket_id: str) -> None:
    try:
        await commit_async(f"bucket delete: {bucket_id}")
    except Exception as e:
        logger.warning("Snapshot hook after bucket delete failed: %s", e)


def after_card_save(card: dict) -> None:
    cid = str(card.get("id") or "").strip()
    try:
        _schedule_commit(f"card save: {cid}")
    except Exception as e:
        logger.warning("Snapshot hook after card save failed: %s", e)


def after_card_delete(card_id: str) -> None:
    try:
        _schedule_commit(f"card delete: {card_id}")
    except Exception as e:
        logger.warning("Snapshot hook after card delete failed: %s", e)


async def after_batch_mutation(reason: str) -> None:
    try:
        await commit_async(reason)
    except Exception as e:
        logger.warning("Snapshot hook after batch mutation failed: %s", e)
