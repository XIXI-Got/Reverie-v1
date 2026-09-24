# P0-1 切片专项 · 实测发现（run1–run4 + T4 + T5）

> 时间：2026-08-14 ｜ 环境：独立测试实例（:1316，`test/data-test-buckets`，全新数据）
> 会话：run1 `b2fffdca9c01` / run2 `6354eaf04596` / run3 `8c0737403e8b` / run4 `2b76f03a1538`（均 mode=project, project_id=slice-test）
> 驱动：`test/p0_1_slice_drive.py`（26 轮脚本对话，3 次话题切换）+ `test/p0_1_t4_continue.py`（重启后 8 轮）

## 〇、四轮对比（核心结论）

| 版本 | 配置 | 卡片数 | 话题切换命中 | 粒度问题 |
|---|---|---|---|---|
| run1（基线 v1） | 原版 | **1** | 0/3 | 漏切严重：26 轮只切前 15 轮，尾部 11 轮丢失 |
| run2（v2） | shift 比 user-only 关键词 | 8 | 3/3 | 碎片：同话题内每 2 轮一切（用户话术词面零重叠） |
| run3（v2.1） | + min_shift_chars=1200 | 9 | 3/3 | 仍碎片（打包节点大，2 节点即超 1200） |
| run4（v2.2 定稿） | + min_shift_chars=2000 | **5** | 3/3 | 合理：每话题段 ~1 卡，区间连续无漏切 |

**定稿配置**：`live_slice_topic_overlap: 3`（shift 比 user-only）+ `live_slice_min_shift_chars: 2000`。
run4 卡片分布：t8 长度切(节点1-5=工作A) → t14 shift(6-8=个人B) → t18 shift(9-10=技术C段1) → t20 shift(11-12=技术C段2→工作A) → t25 长度切(13-16=工作A返回+收尾)。技术C 内部 1 次 false-positive shift（common=2<3），可接受。

## 一、run1 结果（26 轮，3 次话题切换）

- **只产生 1 张卡**：`card_ebb54d60d418`，节点 1–6，reason=`len:3373`，前 15 轮内容（excerpt 2761 字符）
- **3 次话题切换（turn 8→个人B / turn 14→技术C / turn 20→回到工作A）全部未触发 shift**
- 剩余 11 轮（turns 16–26）未切片，尾部内容滞留链上

## 二、根因分析（读代码 + 实测数据）

### 1. 切片粒度偏粗，话题切换形同虚设
- shift 判定（`live_card_bridge._detect_boundary`）：`len(prev_acc_kw) >= 5 and len(common) < overlap(3)`
- `acc_kw` 是**窗口内累积并集**，随轮数增长到 20+ 词；而 `cur_kw` 包含整段 assistant 回复
- assistant 回复长（200–300 字符）且常**回顾多主题**（模型会带出先前话题的词）→ `common >= 3` 几乎恒成立 → 粘滞
- 实测：turns 1–26 中 shift 触发 0 次

### 2. 长度判定"双轨不一致"
- 边界触发用**逐轮 turn_text 长度**累加（`acc_chars`，每轮 ~200–400）
- 窗口判定用**节点内容长度**（`window_chars`）；而链是**打包式**（`live_chain._maybe_compact`：每 4 轮打包成 1 个节点，~900–1300 字符/节点）
- 结果：`len:3373` 是"轮尺度"的 3373，实际窗口选了 6 个打包节点 ≈ 前 15 轮内容；3000 字符阈值在两个尺度下语义完全不同

### 3. 节点索引易变 → 卡片区间漂移
- `_maybe_compact` 每次打包后**重编号**（`live_chain.py:200-202`）
- 卡片 `node_start/node_end` 存的是**切片时**的索引；后续打包重编号后，卡片区间在最终链上指向的内容变了
- 实测：卡片(1–6)切片时 = turns 1–15；最终链索引 1–6 = turns 1–24（内容已偏移）

### 4. keep_recent=2 + 无 flush → 对话尾部永不落卡
- `_window_end` 非 len 触发时窗口截到 `turn_index - 2`
- 对话结束没有 flush：turns 16–26（11 轮）未进任何卡片；最后 2 轮以 live_chat 单节点留在链上
- 结论：**长对话尾部记忆会系统性丢失**（除非后续内容继续累积触发长度切片）

## 三、T4 重启漂移结果（重启后 8 轮续跑，turns 27–34）

- **hydration 恢复生效**：重启后 start_idx 从旧卡 node_end+1=7 恢复，无重复卡、无崩溃
- **重启后 8 轮仍无新切片**：`acc_chars` 清零后 8 轮只累积 ~2800 < 3000 → len 未触发；shift 依旧粘滞（assistant 回复带出多主题词，common ≥ 3）
- **量化结论**：重启漂移 = 长度/漂移累积完全重置，切片时机整体后移；与代码注释（"timing 可漂移，接受现状"）一致；但由于 shift 判定本就几乎不触发，重启对实际切卡数影响被掩盖
- **区间漂移依旧**：start_idx 基于旧 `node_end+1`，而续跑打包又重编号节点 → 卡片区间与实际链节点的对应关系进一步失效
- 续跑 8 轮 token：total ≈ 11399+11677+12053+12430+…（详见 `p0_1_t4_summary.json`），平均 ~1.15 万 tokens/轮（长上下文下成本显著上升，供 P2-7 参考）

## 四、T5 字段消费矩阵（排除 backup/）

| 字段 | 主要消费点（core/、routers/、wander/、stores/） | 用途 | 冗余判断 |
|---|---|---|---|
| `content` | memory_match:348（正文匹配）、card_surfacing:110/655/693/768/800/860/866/911（紧凑展示/检索）、live_card_annotate:76（标注输入）、memory_service:1281/1718 | 检索正文、标注输入、紧凑展示 | 必需 |
| `excerpt` | card_surfacing:97/109/383/539、vault:664、topic_mixer:549、utils:1011、memory_vault_helpers | 预览/渲染 | **live 卡与 content 完全重复**（live_card_bridge:171-172 两者同 body），仅存储冗余；其他来源卡未用 |
| `summary` | card_surfacing:96/108/361/386/446/528/990、memory_service:411/1833/2055、vault:624/663、llm_rerank:104、memory_vault_helpers:190、utils:1011 | 注入/预览/rerank 输入 | **消费最重**，质量直接影响对话 |
| `topic_labels` | card_surfacing:39/99/435/992、spreading_activation:134、network_graph:461、sleep:93、topic_mixer:550、vault:627/667、LabelIndexStore 写入、live_card_annotate:158（embedding 文本） | 标签索引、激活扩散、surfacing 关键词、向量输入 | 必需（检索第二入口） |

**结论**：无真正"死字段"；唯一冗余是 live 卡 `excerpt == content`（约等于每卡多存一份正文）。`summary` 是注入/rerank 的主字段，`topic_labels` 是标签检索/激活的主入口——两者的 LLM 标注质量是记忆可用的关键。

## 五、修复方案（用户已拍板：先备份改前版本，再修）—— 已实施并验证

**基线快照**：`backup/live-slice-fix-prebasis-2026-08-14-200836/`（含本次 P0-1 修复候选文件的改前版本 + P0-2 改动后版本）

**已实施修复（P0-1 v2 → v2.2，均已在 run2/3/4 实测）**：
1. **shift 判定修正（v2）**：shift 只比「用户话术」关键词（`user_text` 参数，排除 assistant 回顾）；acc_kw 累积窗口仍含 user+assistant（代表卡片内容主题）。已验证：3 次话题切换全部触发（run1 为 0）
2. **统一长度口径（v2）**：`_detect_boundary` 的 len 触发改用节点窗口字符数（与 `_pick_slice_end` 同尺度）
3. **防碎片（v2.1→v2.2）**：`live_slice_min_shift_chars`（默认 max_chars*0.4，实测定稿 2000）——shift 需窗口达到最小字符量，避免同话题内用户话术词面零重叠导致的每 2 轮碎切
4. **卡片区间防漂移（v2）**：已切节点打 `frozen` 标记，`live_chain._maybe_compact` 跳过冻结节点 → 卡片 node_start/end 与 hydration 游标稳定
5. **尾部 flush（v2）**：`flush_tail`（对话 clear/delete 前）+ `flush_all_stale_tails`（后台兜底周期，每 interval 扫一次 live 链）；DELETE 已接入 routers/chat.py

**留待观察**：excerpt 去重（fix 5）——live 卡 `excerpt==content` 仅存储冗余，暂不动。

## 附录：extract_keywords 行为（2026-08-14 实测）

- 使用 jieba 分词，过滤长度 <2 的词；单轮 30–60 字话术产出 ~8 个关键词
- 含义：user-only 关键词集足够支撑 `len(prev_acc_kw) >= 5` 守卫；shift 粘滞主因 = assistant 回复（长且跨主题回顾）把 cur_kw 撑大 → 排除 assistant 是正确杠杆
