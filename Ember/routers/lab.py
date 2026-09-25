from fastapi import APIRouter, Body

from lab_store import is_lab_store, lab_status, wipe_lab_store
from routers.deps import config, logger, _ok, _err

router = APIRouter()


def _lab_or_403():
    if is_lab_store(config):
        return None
    return _err("current buckets_dir is the live store; start the lab with python test/eval/memory_lab.py serve", 403)


@router.get("/api/lab/status")
async def lab_status_route():
    try:
        buckets = str(config.get("buckets_dir") or "")
        data = lab_status(buckets)
        data["lab_store"] = is_lab_store(config)
        return _ok(data)
    except Exception as e:
        logger.exception("lab status failed")
        return _err(f"lab status error: {e}", 500)


@router.post("/api/lab/wipe")
async def lab_wipe_route(payload: dict = Body(default={})):
    blocked = _lab_or_403()
    if blocked is not None:
        return blocked
    try:
        confirm = str((payload or {}).get("confirm") or "").strip().lower()
        if confirm not in ("wipe", "1", "true", "yes"):
            return _err("pass {\"confirm\": \"wipe\"} to empty the lab store", 422)
        result = wipe_lab_store(str(config.get("buckets_dir") or ""))
        return _ok(result)
    except ValueError as e:
        return _err(str(e), 403)
    except Exception as e:
        logger.exception("lab wipe failed")
        return _err(f"lab wipe error: {e}", 500)
