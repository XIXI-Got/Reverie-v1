from fastapi import APIRouter, Body

from routers.deps import config, logger, conversation_store, chat_engine, _ok, _err
from experiment_runner import get_run, list_runs, start_run, normalize_definition

router = APIRouter()


@router.get("/api/experiments")
async def list_experiments():
    try:
        return _ok({"runs": list_runs(config)})
    except Exception as e:
        logger.exception("list_experiments failed")
        return _err(f"list experiments error: {e}", 500)


@router.post("/api/experiments")
async def create_experiment(payload: dict = Body(default={})):
    try:
        defn = normalize_definition(payload.get("definition") or payload)
        if not defn["turns"]:
            return _err("turns required", 422)
        run = await start_run(defn, conversation_store, chat_engine, config)
        return _ok(run.summary())
    except Exception as e:
        logger.exception("create_experiment failed")
        return _err(f"create experiment error: {e}", 500)


@router.get("/api/experiments/{run_id}")
async def get_experiment(run_id: str):
    try:
        run = get_run(run_id)
        if run:
            return _ok(run.summary())
        for item in list_runs(config):
            if item.get("id") == run_id:
                return _ok(item)
        return _err("run not found", 404)
    except Exception as e:
        logger.exception("get_experiment failed")
        return _err(f"get experiment error: {e}", 500)


@router.post("/api/experiments/{run_id}/continue")
async def continue_experiment(run_id: str):
    run = get_run(run_id)
    if not run:
        return _err("run not found or already finished", 404)
    if run.status != "paused":
        return _err(f"run is {run.status}, not paused", 409)
    run.continue_run()
    return _ok(run.summary())


@router.post("/api/experiments/{run_id}/stop")
async def stop_experiment(run_id: str):
    run = get_run(run_id)
    if not run:
        return _err("run not found or already finished", 404)
    run.request_stop()
    return _ok(run.summary())
