# ============================================================
# Coordinated M1 snapshot + M3 integrity hooks for write paths.
# ============================================================

from __future__ import annotations

import asyncio
import logging
import threading
from typing import TYPE_CHECKING

from integrity import record_bucket_id, record_card, record_chain, record_group, record_write
from snapshot import commit_async

if TYPE_CHECKING:
    from bucket_manager import BucketManager

logger = logging.getLogger("ember.audit")


def _schedule_commit(reason: str) -> None:
    async def _run() -> None:
        await commit_async(reason)

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_run())
    except RuntimeError:
        threading.Thread(target=lambda: asyncio.run(_run()), daemon=True).start()


async def after_bucket_write(bucket_mgr: "BucketManager", bucket_id: str, op: str) -> None:
    try:
        record_bucket_id(bucket_mgr, bucket_id)
    except Exception as e:
        logger.warning("Integrity hook after bucket %s failed: %s", op, e)
    try:
        await commit_async(f"bucket {op}: {bucket_id}")
    except Exception as e:
        logger.warning("Snapshot hook after bucket %s failed: %s", op, e)


async def after_bucket_delete(bucket_id: str) -> None:
    try:
        record_write("bucket", bucket_id, None)
    except Exception as e:
        logger.warning("Integrity hook after bucket delete failed: %s", e)
    try:
        await commit_async(f"bucket delete: {bucket_id}")
    except Exception as e:
        logger.warning("Snapshot hook after bucket delete failed: %s", e)


def after_card_save(card: dict) -> None:
    cid = str(card.get("id") or "").strip()
    try:
        record_card(card)
    except Exception as e:
        logger.warning("Integrity hook after card save failed: %s", e)
    try:
        _schedule_commit(f"card save: {cid}")
    except Exception as e:
        logger.warning("Snapshot hook after card save failed: %s", e)


def after_card_delete(card_id: str) -> None:
    try:
        record_write("card", card_id, None)
    except Exception as e:
        logger.warning("Integrity hook after card delete failed: %s", e)
    try:
        _schedule_commit(f"card delete: {card_id}")
    except Exception as e:
        logger.warning("Snapshot hook after card delete failed: %s", e)


def after_chain_save(chain: dict) -> None:
    cid = str(chain.get("id") or "").strip()
    try:
        record_chain(chain)
    except Exception as e:
        logger.warning("Integrity hook after chain save failed: %s", e)
    try:
        _schedule_commit(f"chain save: {cid}")
    except Exception as e:
        logger.warning("Snapshot hook after chain save failed: %s", e)


def after_chain_delete(chain_id: str) -> None:
    try:
        record_write("chain", chain_id, None)
    except Exception as e:
        logger.warning("Integrity hook after chain delete failed: %s", e)
    try:
        _schedule_commit(f"chain delete: {chain_id}")
    except Exception as e:
        logger.warning("Snapshot hook after chain delete failed: %s", e)


def after_group_save(group: dict) -> None:
    gid = str(group.get("id") or "").strip()
    try:
        record_group(group)
    except Exception as e:
        logger.warning("Integrity hook after group save failed: %s", e)
    try:
        _schedule_commit(f"group save: {gid}")
    except Exception as e:
        logger.warning("Snapshot hook after group save failed: %s", e)


async def after_batch_mutation(reason: str) -> None:
    try:
        await commit_async(reason)
    except Exception as e:
        logger.warning("Snapshot hook after batch mutation failed: %s", e)
