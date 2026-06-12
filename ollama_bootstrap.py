# ============================================================
# Module: Ollama bootstrap (ollama_bootstrap.py)
# Ensure Ollama is running + embedding model pulled on backend startup.
# ============================================================

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
import time
from typing import Any
from urllib.parse import urlparse

import httpx

logger = logging.getLogger("reverie.ollama")

_ollama_proc: subprocess.Popen | None = None


def _ollama_host_from_config(config: dict) -> str:
    embed = config.get("embedding", {}) or {}
    explicit = (embed.get("ollama_host") or "").strip()
    if explicit:
        return explicit.rstrip("/")
    base = (embed.get("base_url") or "http://localhost:11434/v1").strip()
    parsed = urlparse(base)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return "http://localhost:11434"


def _is_ollama_backend(config: dict) -> bool:
    embed = config.get("embedding", {}) or {}
    if not bool(embed.get("enabled", True)):
        return False
    base = (embed.get("base_url") or "").lower()
    key = (embed.get("api_key") or "").lower()
    return "11434" in base or "ollama" in base or "ollama" in key


def _bootstrap_cfg(config: dict) -> dict:
    embed = config.get("embedding", {}) or {}
    return {
        "host": _ollama_host_from_config(config),
        "model": embed.get("model", "nomic-embed-text"),
        "auto_start": bool(embed.get("auto_start_ollama", True)),
        "pull_on_startup": bool(embed.get("pull_on_startup", True)),
        "warmup_on_startup": bool(embed.get("warmup_on_startup", True)),
        "wait_seconds": int(embed.get("startup_wait_seconds", 90)),
        "poll_interval": float(embed.get("startup_poll_interval", 1.5)),
    }


async def _http_get_json(url: str, timeout: float = 3.0) -> dict | None:
    try:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return resp.json()
    except Exception:
        return None


async def is_ollama_up(host: str) -> bool:
    data = await _http_get_json(f"{host}/api/version")
    return bool(data and data.get("version"))


async def list_local_models(host: str) -> list[str]:
    data = await _http_get_json(f"{host}/api/tags")
    if not data:
        return []
    models = []
    for item in data.get("models") or []:
        name = (item.get("name") or "").strip()
        if name:
            models.append(name)
    return models


def _model_present(model: str, available: list[str]) -> bool:
    if not model:
        return False
    m = model.strip()
    if m in available:
        return True
    # ollama tags may omit :latest suffix
    base = m.split(":")[0]
    return any(a == m or a.startswith(base + ":") or a == base for a in available)


def _spawn_ollama_serve() -> bool:
    """Start `ollama serve` if CLI exists. Returns True if spawn attempted."""
    global _ollama_proc
    if _ollama_proc and _ollama_proc.poll() is None:
        return True
    try:
        creationflags = 0
        if sys.platform == "win32":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        _ollama_proc = subprocess.Popen(
            ["ollama", "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        logger.info("started `ollama serve` (pid=%s)", _ollama_proc.pid)
        return True
    except FileNotFoundError:
        logger.warning(
            "ollama CLI not found in PATH — install Ollama or start the app manually"
        )
        return False
    except Exception as e:
        logger.warning(f"failed to start ollama serve: {e}")
        return False


def _pull_model_sync(model: str, timeout: int = 600) -> bool:
    try:
        logger.info("pulling ollama model: %s", model)
        proc = subprocess.run(
            ["ollama", "pull", model],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            logger.warning(
                "ollama pull failed (%s): %s",
                proc.returncode,
                (proc.stderr or proc.stdout or "")[:300],
            )
            return False
        return True
    except FileNotFoundError:
        return False
    except subprocess.TimeoutExpired:
        logger.warning("ollama pull timed out for %s", model)
        return False
    except Exception as e:
        logger.warning(f"ollama pull error: {e}")
        return False


async def _warmup_embedding(host: str, model: str) -> bool:
    url = f"{host}/v1/embeddings"
    payload = {"model": model, "input": "reverie warmup"}
    try:
        async with httpx.AsyncClient(timeout=60.0, trust_env=False) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            body = resp.json()
        ok = bool((body.get("data") or [{}])[0].get("embedding"))
        if ok:
            logger.info("ollama embedding warmup OK (%s)", model)
        return ok
    except Exception as e:
        logger.warning(f"ollama embedding warmup failed: {e}")
        return False


async def ensure_ollama_ready(config: dict) -> dict[str, Any]:
    """
    On backend startup:
    1. Wait for Ollama HTTP (optionally spawn `ollama serve`)
    2. Pull embedding model if missing
    3. Warmup embedding endpoint
    """
    if not _is_ollama_backend(config):
        return {"status": "skipped", "reason": "not_ollama_backend"}

    cfg = _bootstrap_cfg(config)
    host = cfg["host"]
    model = cfg["model"]
    result: dict[str, Any] = {
        "status": "pending",
        "host": host,
        "model": model,
    }

    deadline = time.monotonic() + max(5, cfg["wait_seconds"])
    started = False

    while time.monotonic() < deadline:
        if await is_ollama_up(host):
            break
        if cfg["auto_start"] and not started:
            started = _spawn_ollama_serve()
        await asyncio.sleep(cfg["poll_interval"])
    else:
        result["status"] = "unavailable"
        result["hint"] = (
            "Ollama 未响应。可手动打开 Ollama 应用，或设置 embedding.auto_start_ollama: false "
            "并仅用链内模糊浮现（无需向量）。"
        )
        return result

    result["ollama_up"] = True
    models = await list_local_models(host)
    result["models"] = models

    if cfg["pull_on_startup"] and not _model_present(model, models):
        pulled = await asyncio.to_thread(_pull_model_sync, model)
        result["pulled"] = pulled
        if pulled:
            models = await list_local_models(host)
            result["models"] = models

    if cfg["warmup_on_startup"]:
        result["warmed"] = await _warmup_embedding(host, model)

    result["status"] = "ready" if _model_present(model, result.get("models") or models) else "degraded"
    if result["status"] == "degraded":
        result["hint"] = f"模型 {model} 未就绪，请运行: ollama pull {model}"
    return result


def ensure_ollama_sync(config: dict) -> dict[str, Any]:
    """Blocking wrapper for start.ps1 / CLI."""
    return asyncio.run(ensure_ollama_ready(config))


def main() -> int:
    from utils import load_config, setup_logging

    cfg = load_config()
    setup_logging(cfg.get("log_level", "INFO"))
    out = ensure_ollama_sync(cfg)
    print(out)
    return 0 if out.get("status") in ("ready", "skipped") else 1


if __name__ == "__main__":
    raise SystemExit(main())
