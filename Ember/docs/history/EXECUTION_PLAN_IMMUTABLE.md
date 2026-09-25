# 记忆防篡改执行方案（工单 M1–M3）

> 版本：v1 · 2026-07-03 · 基线：main `7a873ad`（重构 A–G + E2 两期已落地）
> 目标分三层：**改了可恢复（M1）→ 应用层防改（M2）→ 被改可检测（M3）**。合计约 2 人日。
> 边界声明：单机上不存在对管理员权限的「绝对不可修改」；本方案目标是防应用层误改/恶意 API 调用，并让磁盘级篡改可发现、可回滚。
> 三个工单相互独立，可并行；推荐按 M1 → M2 → M3 顺序上线。

---

## M1 · 数据目录 git 快照（0.5 人日，性价比最高）

**目标**：`buckets_dir`（含 .md 桶、cards/、chains/、labels/）拥有完整修改历史，任何来源的改动可 diff、可回滚。

**改动**
1. 新增 `core/snapshot.py`：
   - `ensure_repo()`：若 `buckets_dir/.git` 不存在则 `git init`，写入数据目录专用 `.gitignore`（排除 `*.db`、`*.db-wal`、`.dashboard_sessions.json` 等高频写/敏感文件，快照只管记忆内容本体）。
   - `commit_async(reason: str)`：`git add -A && git commit -m "<reason>"`，用 `asyncio.to_thread` + debounce（如 30s 内多次写只提交一次），失败仅 warning 不阻塞业务。
2. 接线：在写路径收敛点各加一次 `commit_async`——`BucketManager.create/update/archive/delete`、`CardStore.save/delete`、dedup 合并完成处、decay 归档周期结束处。
3. `api.py` lifespan 启动时调 `ensure_repo()`。
4. 配置项 `snapshot.enabled: true`、`snapshot.debounce_seconds: 30`（`config.ember.yaml`）。
5. 可选加分项（默认关）：`snapshot.remote` 配置远端地址，commit 后异步 push，防本机全盘沦陷。

**验收**
- hold 一条记忆 → `git -C <buckets_dir> log` 出现新 commit；手工改一个 .md 后下次任意写操作，diff 可见该篡改。
- 高频写（导入 100 条）不产生 100 个 commit（debounce 生效）；主代码仓库 `git status` 不受数据仓库影响。

---

## M2 · 应用层不可变标记（0.5 人日）

**目标**：标记为 `immutable` 的桶/卡片，任何上层调用方（MCP trace、REST delete、dedup 合并、LLM merge 写入、decay 归档）都无法修改或删除。

**改动**
1. 元数据新增 `immutable: bool`（桶 frontmatter / 卡片 JSON 字段）。
2. **在写路径最底层统一拦截**（这是关键，别在各路由分别加判断）：
   - `core/bucket_manager.py`：`update()`、`archive()`、`delete()` 入口处，目标桶 `immutable=true` 时抛 `MemoryImmutableError`（新异常类，放 `core/utils.py`）。
   - `stores/card_store.py`：`save()` 检测到已存在同 id 且旧记录 `immutable=true` 时拒绝覆盖；`delete()` 同理。
3. 上层适配：
   - `MemoryService.hold_with_merge()`：merge 候选若 immutable，跳过合并改走新建（不报错）。
   - `dedup_engine`：去重对里含 immutable 的一律保留该条，不删不并。
   - `decay_engine.run_decay_cycle()`：immutable 桶跳过归档（等同现有 pinned 行为，但语义独立、互不隐含）。
   - REST/MCP 的 trace、DELETE 端点捕获 `MemoryImmutableError` → 返回 403 + 明确错误文案。
4. 设置/解除入口：`POST /api/memories/{id}/immutable`（body: `{on: bool, password: str}`），**需重新验证 Dashboard 密码**（调 `dashboard_auth.verify_any_password`），防止会话被劫持后解锁。解除操作写一条事件到 EventStore 留痕。
5. 前端（可选，0.25 人日内）：详情面板加锁形标记与开关，走上述端点。

**验收**
- 对 immutable 桶分别执行：REST trace 修改、REST 删除、MCP trace、触发 dedup、触发 decay 归档——内容与文件均不变，API 返回 403 或静默跳过（按上表语义）。
- 解除需密码，错误密码 401；解除动作在 EventStore 可查。
- grep 断言：路由层无 `immutable` 判断逻辑（全部在 bucket_manager/card_store 底层）。

---

## M3 · 哈希链完整性校验（1 人日）

**目标**：磁盘级篡改（绕过应用直接改文件）可被检测并告警。

**改动**
1. 新增 `core/integrity.py`：
   - 审计日志 `buckets_dir/.integrity_log.jsonl`，**append-only**，每条：`{seq, ts, item_type, item_id, content_sha256, prev_entry_sha256}`——`prev_entry_sha256` 为上一整条记录的哈希，构成链式结构，篡改历史任意一条都会断链。
   - `record_write(item_type, item_id, content)`：写路径 hook，同 M1 的接线点（bucket/card 的 create/update/delete；delete 记 `content_sha256: null`）。
   - `verify_all() -> IntegrityReport`：三项校验——(a) 链自身连续性；(b) 每个现存文件的当前哈希 == 链上该 id 最新记录；(c) 链上未标删除但文件缺失的项。返回 `{ok, broken_chain, modified: [...], missing: [...]}`。
2. 调度：`api.py` lifespan 启动时跑一次 `verify_all`（结果进日志）；decay 周期尾部各跑一次；新增 `GET /api/integrity`（需认证）供前端拉取报告。
3. 告警呈现：Config 页顶部红条显示 `modified/missing` 数量与 id 列表（前端 0.25 人日）。
4. 注意事项写给实施人：
   - 哈希对象是**规范化内容**（桶 = frontmatter 排序后 + 正文；卡片 = JSON `sort_keys=True`，排除 `updated`/`score` 等系统字段——decay 写 score 不应触发告警，M2 的 decay score 写入需调用 `record_write` 更新哈希，或将 score 移出被哈希字段，二选一，推荐后者）。
   - 日志文件本身可被删——这是已接受的边界（M1 的 git 历史 + 可选远端 push 是兜底），文档中明示，不做过度设计。

**验收**
- 正常写入 N 条后 `verify_all` 全绿；手工改一个 .md 的正文 → 报告 `modified` 命中该 id；手工删一个卡片 JSON → `missing` 命中；手工改审计日志中间一行 → `broken_chain=true`。
- 全量校验 500 条数据耗时 <2s（纯本地哈希，无 LLM/网络）。

---

## 回归清单（三工单合入后）

1. hold / trace / delete / dedup / decay / 导入切片全流程正常（非 immutable 数据行为零变化）。
2. immutable 全矩阵（M2 验收表）+ 篡改检测三场景（M3 验收表）+ git 快照回滚一次实操（M1）。
3. 性能抽查：连续导入 100 条，写路径新增开销（快照 debounce + 哈希记录）不使总耗时增加超过 10%。
4. `python -c "import api, server"`、`npm run build` 通过。
