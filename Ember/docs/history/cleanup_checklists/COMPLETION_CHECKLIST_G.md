# 项目清理 — 完工清单（工单 G）

**分支**：`temp/fix-zero-hit`  
**填报日期**：2026-09-25  

---

## 命名统一 `breath` → `emerge`

### 后端
- `routers/emerge.py`：`POST /api/emerge`
- `core/memory_service.py`：工具 `emerge`、`emerge_data`、`_emerge_chat_data`
- `core/tool_formatters.py`：`format_emerge_text` / `format_emerge_chat_text`
- `server.py`：MCP 仅 `emerge`；`/emerge-hook`；webhook `emerge` / `emerge_hook`
- `api.py`：路由与 `_AUTH_EXEMPT_ALWAYS` 含 `/api/emerge`

### 前端
- `api.emerge`、`EmergeHit` / `EmergeResponse` 等
- 组件：`ChatPage`、`SearchPage`、`SurfacingPreviewPanel`、`MemoryDrawer`、`MessageStream`
- `vite.config.ts`：`/emerge-hook` 代理
- `index.css`： mascot 动画名去掉 `breath` 子串

### 验收
| 项 | 结果 |
|----|------|
| `rg -i breath`（排除 history / _scratch / output / cleanup 计划） | **0** |
| `npm run build`（frontend） | ✓ |

---

## 建议 commit / tag（不 push）

```text
cleanup(G): rename breath to emerge across REST, MCP, and frontend
git tag cleanup-G-20260925
```

---

## 清理计划收尾

全部工单 B–G 完成后，可将 `EXECUTION_PLAN_PROJECT_CLEANUP.md` → `docs/history/`。
