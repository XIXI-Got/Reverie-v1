# Project-mode experiment scaffold: plan → execute known tools → persist results.
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from file_workspace import FileWorkspace, FileWorkspaceError

logger = logging.getLogger("ember.experiments")

EXPERIMENT_TEMPLATE = """# 实验模板

## 目标


## 假设


## 步骤

1.
2.
3.

## 预期结果


## 实际结果


## 结论

"""

EXPERIMENT_TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "run_experiment",
            "description": (
                "在当前项目工作区创建 experiments/{name}/，写入 plan.md，"
                "按顺序执行 steps 中可解析的工具调用，并把结果写入 results.md / summary.md。"
                "steps 建议写成 JSON：{\"tool\":\"reindex_card\",\"arguments\":{\"card_id\":\"...\"}} "
                "或 reindex_card(card_id=...)。支持 file_* / emerge / hold / trace / grow / "
                "reindex_card / reindex_bucket。自然语言步骤会记入计划但不自动执行。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "experiment_name": {"type": "string", "description": "实验目录名"},
                    "description": {"type": "string", "description": "实验目的与假设"},
                    "steps": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可执行步骤（工具调用 JSON 或 tool(arg=val)）",
                    },
                    "expected_outcome": {"type": "string", "description": "预期结果"},
                },
                "required": ["experiment_name", "description", "steps"],
            },
        },
    },
]

EXPERIMENT_TOOL_NAMES = frozenset(t["function"]["name"] for t in EXPERIMENT_TOOLS)

_NAME_RE = re.compile(r"[^\w\u4e00-\u9fff\-]+")
_CALL_RE = re.compile(r"^([a-z_][a-z0-9_]*)\s*\((.*)\)\s*$", re.I | re.S)
_TOKEN_RE = re.compile(r"^([a-z_][a-z0-9_]*)\s+(.+)$", re.I | re.S)
_KW_RE = re.compile(
    r"([a-z_][a-z0-9_]*)\s*=\s*(?:\"((?:\\.|[^\"])*)\"|'((?:\\.|[^'])*)'|([^,\s]+))",
    re.I,
)

ALLOWED_STEP_TOOLS = frozenset({
    "file_list", "file_read", "file_write", "file_mkdir", "file_restore",
    "emerge", "hold", "trace", "grow",
    "reindex_card", "reindex_bucket",
})
MAX_STEPS = 30
MAX_RESULT_CHARS = 4000


def sanitize_experiment_name(name: str) -> str:
    raw = str(name or "").strip()
    if "/" in raw or "\\" in raw:
        raise FileWorkspaceError("无效 experiment_name")
    s = _NAME_RE.sub("_", raw).strip("._-")
    s = s[:80]
    if not s or s in {".", ".."} or s.startswith("_"):
        raise FileWorkspaceError("无效 experiment_name")
    return s


def ensure_experiment_template(root: Path) -> None:
    path = root / "experiments" / "_template.md"
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(EXPERIMENT_TEMPLATE, encoding="utf-8")


def parse_step(step: str) -> dict | None:
    raw = str(step or "").strip()
    if not raw:
        return None
    if raw.startswith("{") and raw.endswith("}"):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict):
            return None
        tool = str(data.get("tool") or data.get("name") or "").strip()
        args = data.get("arguments") or data.get("args") or {}
        if not isinstance(args, dict):
            args = {}
        if tool:
            return {"tool": tool, "arguments": args}
        return None
    m = _CALL_RE.match(raw)
    if m:
        return {"tool": m.group(1), "arguments": _parse_kwargs(m.group(2))}
    m = _TOKEN_RE.match(raw)
    if m:
        return {"tool": m.group(1), "arguments": _parse_kwargs(m.group(2))}
    return None


def _parse_kwargs(inner: str) -> dict:
    args: dict[str, Any] = {}
    blob = (inner or "").strip()
    if not blob:
        return args
    if blob.startswith("{") and blob.endswith("}"):
        try:
            data = json.loads(blob)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    for m in _KW_RE.finditer(blob):
        key = m.group(1)
        val = m.group(2) if m.group(2) is not None else (
            m.group(3) if m.group(3) is not None else m.group(4)
        )
        if val in ("true", "True"):
            args[key] = True
        elif val in ("false", "False"):
            args[key] = False
        else:
            try:
                if val is not None and re.fullmatch(r"-?\d+", val):
                    args[key] = int(val)
                else:
                    args[key] = val
            except (TypeError, ValueError):
                args[key] = val
    return args


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


async def run_experiment(
    *,
    experiment_name: str,
    description: str,
    steps: list,
    expected_outcome: str = "",
    workspace: FileWorkspace,
    execute_tool: Callable[[str, dict], Awaitable[str]],
) -> str:
    name = sanitize_experiment_name(experiment_name)
    ensure_experiment_template(workspace.root)
    rel_dir = f"experiments/{name}"
    workspace.mkdir(rel_dir)

    step_lines = []
    for i, raw in enumerate(list(steps or [])[:MAX_STEPS], start=1):
        step_lines.append(f"{i}. {raw}")
    plan = (
        f"# {name}\n\n"
        f"## 目标\n\n{description}\n\n"
        f"## 假设\n\n{description}\n\n"
        f"## 步骤\n\n" + ("\n".join(step_lines) or "（无）") + "\n\n"
        f"## 预期结果\n\n{expected_outcome or '（未填写）'}\n"
    )
    workspace.write(f"{rel_dir}/plan.md", plan)
    workspace.write(f"{rel_dir}/results.md", f"# {name} 结果\n\n")

    results: list[dict] = []
    for i, raw in enumerate(list(steps or [])[:MAX_STEPS], start=1):
        parsed = parse_step(str(raw))
        status = "skipped"
        output = "未解析为工具调用，已记入计划，未自动执行。"
        tool = ""
        args: dict = {}
        if parsed:
            tool = str(parsed.get("tool") or "")
            args = dict(parsed.get("arguments") or {})
            if tool not in ALLOWED_STEP_TOOLS:
                status = "skipped"
                output = f"工具 {tool} 不在实验白名单内，未执行。"
            else:
                try:
                    output = await execute_tool(tool, args)
                    status = "ok"
                except Exception as e:
                    status = "error"
                    output = f"{type(e).__name__}: {e}"
                    logger.warning("experiment step %s failed: %s", i, e)
        clip = (output or "")[:MAX_RESULT_CHARS]
        block = (
            f"## Step {i} · {_now()}\n\n"
            f"- status: {status}\n"
            f"- tool: {tool or '—'}\n"
            f"- input: {raw}\n\n"
            f"```\n{clip}\n```\n\n"
        )
        existing = workspace.read(f"{rel_dir}/results.md")
        workspace.write(f"{rel_dir}/results.md", existing + block)
        results.append({"index": i, "status": status, "tool": tool, "output": clip})

    ok_n = sum(1 for r in results if r["status"] == "ok")
    skip_n = sum(1 for r in results if r["status"] == "skipped")
    err_n = sum(1 for r in results if r["status"] == "error")
    summary = (
        f"# {name} 汇总\n\n"
        f"- 时间: {_now()}\n"
        f"- 描述: {description}\n"
        f"- 步骤数: {len(results)}\n"
        f"- 成功: {ok_n} / 跳过: {skip_n} / 失败: {err_n}\n"
        f"- 预期: {expected_outcome or '（未填写）'}\n\n"
        f"## 实际结果\n\n"
        + "\n".join(
            f"- step {r['index']} [{r['status']}] {r['tool'] or 'narrative'}"
            for r in results
        )
        + "\n\n## 结论\n\n"
        + (
            "全部可解析步骤已执行。"
            if err_n == 0
            else "存在失败步骤，请阅读 results.md。"
        )
        + "\n"
    )
    workspace.write(f"{rel_dir}/summary.md", summary)
    return summary


async def execute_experiment_tool(
    name: str,
    args: dict | None,
    *,
    workspace: FileWorkspace,
    execute_tool: Callable[[str, dict], Awaitable[str]],
) -> str:
    args = args or {}
    if name != "run_experiment":
        return f"未知实验工具: {name}"
    steps = args.get("steps") or []
    if isinstance(steps, str):
        steps = [steps]
    if not isinstance(steps, list):
        return "run_experiment 失败: steps 必须是字符串数组"
    return await run_experiment(
        experiment_name=str(args.get("experiment_name") or ""),
        description=str(args.get("description") or ""),
        steps=steps,
        expected_outcome=str(args.get("expected_outcome") or ""),
        workspace=workspace,
        execute_tool=execute_tool,
    )
