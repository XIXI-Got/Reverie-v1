# 项目清理 — 完工清单（工单 A6：`DecayManager` 补齐 domain_multipliers）

**分支**：`temp/fix-zero-hit`  
**前置 Tag**：`cleanup-A5-done`  
**本工单 Tag**：`cleanup-A6-done`  
**计划文档**：`EXECUTION_PLAN_PROJECT_CLEANUP.md` §工单 A6 / 附录 A  
**填报日期**：2026-09-25  

---

## 1. 变更摘要

| 文件 | 处置 |
|------|------|
| `stores/decay_manager.py` | `_apply_decay_config` 读取 `decay.domain_multipliers`（顶层，键 = 卡片类别）并与旧路径 `decay.adaptive.domain_multipliers` 合并（顶层优先；非正数/非数值跳过）→ `self.domain_multipliers`。新增 `_category_multiplier(card)`：先按卡片中文类别查，再按衰减公式键（personal/technical/…）查，默认 1.0。应用方式：Ebbinghaus **λ×m**（不改新鲜度权重）；半衰期 **half_life÷m**；domain_mode 的 power_law/exponential/blended 与 power_law blend 用 **days×m**。`reload_params` 日志打印 multipliers 前后值。 |
| `stores/decay_manager.py` `run_cycle` | 返回新增 `below_threshold_ids: [card_id, ...]`（`below_threshold` 仍为计数）；日志改为 `checked/scored/below_threshold/archive_threshold/domain_multipliers` 一行。**不做归档**（按计划，D5）。 |
| `stores/decay_manager.py` `_save_score` + `stores/card_store.py` `save(card, *, touch=True)` | 衰减写回 `score` 时 **不再刷新卡片 `updated`**（`touch=False`）。原因见 §4-1。`touch` 默认 True，其他调用方行为不变。 |
| `core/decay_reload.py` | `snapshot_decay_params` 加 `domain_multipliers`，change_log 的 from/to 能看到变化。 |
| `routers/context.py` | `POST /api/context/preset/{name}` 若 `applied_keys` 含 `decay`，调用 `card_decay.reload_params(config)`；响应加 `decay_reloaded: true` 与当前 `domain_multipliers`。（此前预设只改内存 `config["decay"]`，`DecayManager` 不知情。） |
| `routers/deps.py` | `_config_summary().decay` 增加 `domain_multipliers`（取 `DecayManager` 实时值，即 `GET /api/config` 可见）；`_patch_config` 去掉多余的 `global card_decay`。 |

`core/context_budget.py` 未改：预设写的就是顶层 `decay.domain_multipliers`，与新读取路径一致。

## 2. 验收命令与结果

```text
单元核对（临时脚本，已删；30 天、importance 0.8）
  base   个人/技术/工作 = 0.1785 / 0.5657 / 0.1785
  m={个人记忆:2.0, 技术记忆:0.5}  → 0.0398 / 0.6727 / 0.1785      ← 与解析式 λ×2、half_life×2 完全一致
  legacy adaptive.{个人记忆:2.0,news:3.0} + 顶层 {个人记忆:0.5} → 合并 {个人记忆:0.5, news:3.0}（顶层优先）
  reload_params → domain_multipliers 更新
  CardStore.save(touch=False) → updated 不变；run_cycle → below_threshold_ids=['c1']，updated 仍不变

python api.py（实起）+ Bearer 会话（临时创建，已 invalidate）
  启动 cycle 日志：checked=214 scored=129 below_threshold=61 (archive_threshold=0.100,
      domain_multipliers={'news': 3.0, '个人记忆': 1.0, '技术记忆': 0.4, '未分类': 1.0, '工作记忆': 0.8})
      ← 现有 YAML 里的 adaptive.domain_multipliers 首次真正生效（此前对卡片为空操作）
  GET  /api/context/preset/coding/preview → changes 含 decay.domain_multipliers.个人记忆 null→0.3 等
  POST /api/context/preset/coding → {"decay_reloaded":true,"domain_multipliers":{"个人记忆":0.3,"技术记忆":1.0,"工作记忆":1.0,...}}
  日志：DecayManager params reloaded personal.lambda 0.05 -> 0.05,
        domain_multipliers {...技术记忆: 0.4, 工作记忆: 0.8} -> {...个人记忆: 0.3, 技术记忆: 1.0, 工作记忆: 1.0} (loop running=True)
  GET  /api/config → decay.domain_multipliers 切换前后值一致上述
  GET  /api/health 200

python -c "import api; import server"        → OK
python -m pyflakes（触及文件）                → 无新增告警
python test/golden_regression.py             → 13/13 PASS
python test/run_ember_recall_eval.py --k 1,3,5,10,20 --out-name cleanup_A6
  → @1 50.0% / @3 66.2% / @5 74.4% / @10 84.4% / @20 93.2%；L1=104/105  → 与基线一致（衰减分不参与浮现打分，附录 A）
```

## 3. 计划验收项对照

| 验收项 | 结果 |
|--------|------|
| 切换场景预设后，`DecayManager` 日志/状态能看到新 multipliers | ✅ 日志 + `POST` 响应 + `GET /api/config` 三处可见 |
| `recall eval` 不变 | ✅ 完全一致 |
| `run_cycle` 带出 `below_threshold` 的 id 列表并打印数量 | ✅ `below_threshold_ids` + 日志计数 |
| 兼容 `decay.adaptive.domain_multipliers` | ✅ 合并读取；YAML 上提留给 **工单 D** |

## 4. 与计划的偏差 / 追加（需审核知悉）

1. **追加：衰减写回不刷新 `updated`**（`CardStore.save(touch=False)`）。A5 smoke 发现 214 张卡 `updated` 全为当天，`TopicMixer.min_idle_days=3` 永远筛空 → wander 候选为 0。`run_cycle` 每轮对分数变化的卡 `save()`，而 `save()` 无条件写 `updated=now` 是主要来源之一（本轮 129/214）。这是 A6「DecayManager 补齐」范围内的行为修正，但**属新行为**：`updated` 语义收敛为「内容更新」。若审核不认可，回退只需删 `_save_score` 改回 `self.card_store.save(card)`。
   - 注意：已被刷新的 `updated` 不会自动回退；wander 候选要等卡片自然闲置 ≥3 天（或后续工单决定是否用 `created`/`last_active` 作为 idle 依据）。
2. **现有配置立即生效带来的分值变化**：`config.ember.yaml` 的 `adaptive.domain_multipliers` 里 `技术记忆: 0.4`、`工作记忆: 0.8`、`news: 3.0` 之前是死配置，A6 后 技术记忆 半衰期实际变为 60/0.4 = 150 天、工作记忆(→personal 公式) λ×0.8。`news` 键无对应卡片类别，无影响。这是配置作者的原意，但审核端应知道数值会动（recall 不受影响）。
3. `decay.skip_startup_cycle: true` 仍不被 `DecayManager` 读取（启动即跑一轮）→ **工单 D** 死键清单已有，未在此实现。

## 5. 已知遗留（转后续工单）

1. `decay.adaptive.domain_multipliers` → 上提为顶层 `decay.domain_multipliers`（YAML 4 份：`config.ember.yaml` / `config.test1315.yaml` / `config.test1316.yaml` / `test/config.test.p0_2.yaml`）→ **工单 D**。
2. 卡片归档（`below_threshold_ids` 的处置）→ 新行为，不在本计划（D5）。
3. `GET /api/config` 的 `decay.threshold: 0.3` 是旧桶键（`DecayManager` 不读）→ **工单 D**。
