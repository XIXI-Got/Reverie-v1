from fastapi import APIRouter, Body

from demo_seed import clear_demo, demo_status, seed_demo
from routers.deps import config, logger, _ok, _err

router = APIRouter()


@router.get("/api/demo/status")
async def demo_status_route():
    try:
        return _ok(demo_status(config))
    except Exception as e:
        logger.exception("demo status failed")
        return _err(f"demo status error: {e}", 500)


@router.post("/api/demo/seed")
async def demo_seed_route(payload: dict = Body(default={})):
    try:
        force = bool(payload.get("force", False))
        result = await seed_demo(config, force=force)
        return _ok(result)
    except Exception as e:
        logger.exception("demo seed failed")
        return _err(f"demo seed error: {e}", 500)


@router.post("/api/demo/clear")
async def demo_clear_route():
    try:
        result = await clear_demo(config)
        return _ok(result)
    except Exception as e:
        logger.exception("demo clear failed")
        return _err(f"demo clear error: {e}", 500)
