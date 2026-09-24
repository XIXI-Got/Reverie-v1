# 杂事清单（工程侧）

> 说明：本清单只列待办事项，**均未动手执行**。逐项完成后自行勾掉。

---

## 1. breath → emerge 改名未完全替换（字段混用风险）【最高优先】

### 背景

系统里存在两个「功能重合」的检索/浮现能力：

| | breath（旧） | emerge（新） |
|---|---|---|
| 作用 | 检索/浮现记忆 | 浮现记忆卡片（检索/浮现） |
| 数据源 | 旧 `.md` bucket 路径（`active_memory_query` + `bucket_mgr`） | CardStore（`ember_store` + `CardSurfacing`） |
| 字段 | `valence` / `arousal` / `domain` / `digested` / `resolved` / `pinned` / `protected` / `include_adjacent_chunks` / `use_context` / `match_mode` | `card_id` / `title` / `category`(个人记忆\|工作记忆\|技术记忆) / `topic_labels` / `importance` / `pinned` / `excerpt` / `ref` / `summary` |
| MCP 工具 | `breath`（已标 deprecated，转发到 emerge） | `emerge` |

已决定用 **emerge 取代 breath**，但改名只做了一半，导致两套字段/命名混用，后续测试与调整会混淆。

### 需要替换的位置（清单，未动手）

后端：
- `Ember/routers/breath.py` → 重命名为 `emerge.py`；端点 `/api/breath` → `/api/emerge`、`/api/breath-debug` → `/api/emerge-debug`（`/api/query` 保留与否需确认）。
- `Ember/routers/__init__.py`：`from . import breath` → `emerge`。
- `Ember/server.py`：
  - 删除 `breath` MCP 工具（deprecated alias），或保留但确认无字段混用。
  - `emerge` 内 `_fire_webhook("breath", webhook)` → `"emerge"`。
  - 导入 `format_breath_text` → `format_emerge_text`。
- `Ember/core/memory_service.py`：`breath_data()` → `emerge_data()`（内部已有 `_emerge_card_data` / `_format_card_emerge_line`，命名统一）。
- `Ember/core/tool_formatters.py`：`format_breath_text()` → `format_emerge_text()`；「内部 emerge 检索摘要」文案统一。

前端：
- `Ember/frontend/src/lib/api.ts`：`breath()` / `breathDebug()` 方法名、类型 `BreathHit` / `BreathResponse` / `BreathRequestPayload` / `BreathDebugResponse`、注释「Breath / search (for Search & Emerge + Breath Debug tabs)」→ 统一为 emerge。
- `Ember/frontend/src/components/` 以下文件里的 breath 字段/标签：`ChatPage.tsx`、`SearchPage.tsx`、`SurfacingPreviewPanel.tsx`、`chat/MessageStream.tsx`、`chat/MemoryDrawer.tsx`、`TestPage.tsx`。
- `Ember/frontend/src/locales/zh.ts`、`en.ts` 里的 breath 文案。

测试脚本（历史遗留，重命名或归档）：
- `Ember/test/check_breath_path.py`、`Ember/test/p1_4_breath_retest.py`、`Ember/test/output/p1_4_breath_retest.json`、`Ember/test/check_retrieval.py`（内部 `ms.breath_data()`）。

### 目标

统一到一个命名（emerge），彻底移除旧 bucket 字段（`valence`/`arousal`/`digested`/`resolved`/`domain`）与新 card 字段（`card_id`/`category`/`topic_labels`/`importance`/`pinned`/`excerpt`/`ref`）的混用。

---

## 2. 测试目录历史脚本归档（建议）

`Ember/test/` 下散落大量一次性/调试脚本，建议归档到 `_archive/` 或删除，避免混淆：

- 旧时间戳草稿：`_ts_draft.py`、`_ts_post.py`、`_ts_try.py`、`_m1_time_hints.py`（已被 `_add_turnid.py` 取代）。
- 旧深聊改写：`_deep_dive_rewrite.py`（含硬编码 M1，已被 `_deep_dive_apply.py` + `deep_dive_replacements.json` 取代）。
- 一次性 debug/diag/check 脚本：`debug_*.py`、`diag_*.py`、`check_*.py`、`p0_*`、`p1_*`、`p2_*`、`smoke_*` 等。
- 旧 persona：`persona_v1.md`（已标记 obsolete）。
- 旧实验设计：`experiment_design.md`（已被新流程取代）。

## 3. 备份目录清理（建议）

- `Ember/backup/`（ember-full、kw-pipeline、slice-surface 等大量历史快照）、`Ember/frontend-style-backup/`，确认是否需要保留或归档。

## 4. 前端「Ripple v3」遗留（待确认）

- 之前观察到前端某处显示「Ripple v3」，确认是否是命名残留，需统一为 Ember。

---

（以上除第 1 条 breath→emerge 为明确必做外，其余为「建议/待确认」，可按需取舍。）
