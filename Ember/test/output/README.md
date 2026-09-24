# Ember 测试数据索引（test/output/）

> 测试时间：2026-08-14 ｜ 环境：独立测试实例 :1316（`test/data-test-buckets`，全新数据）
> 数据保留：本目录为全部结构化产物；原始对话数据在 `test/data-test-buckets/`（卡片/链/项目工作区）

## 一、产物清单（按测试项）

### P0-1 切片专项（基线 run1 → 修复 run2/3/4）
| 文件 | 内容 | 结论 |
|---|---|---|
| `p0_1_findings.md` | **总发现文档**（四轮对比/根因/修复方案/字段矩阵） | 主参考 |
| `p0_1_slice_summary_run1.json` | v1 基线 26 轮：只切 1 卡，话题切换 0/3 触发 | 漏切严重 |
| `p0_1_slice_summary_run2.json` | v2（user-only shift）：8 卡，3/3 触发，碎片化 | shift 修复生效但每 2 轮一卡 |
| `p0_1_slice_summary_run3.json` | v2.1（min_shift 1200）：9 卡 | 仍碎片 |
| `p0_1_slice_summary_run4.json` | **v2.2 定稿（min_shift 2000）：5 卡，每话题段 ~1 卡** | 定稿配置 |
| `p0_1_slice_run_run{1,2,3,4}.jsonl` | 每轮原始记录（turn/topic/elapsed/usage/新卡） | 明细 |
| `p0_1_t4_summary.json` | 重启漂移（续 8 轮）：hydration 恢复生效、无重复卡、acc 清零时机后移 | 重启漂移量化 |
| `p0_1_flush_check.json` | flush 修复复测：DELETE 产出 2 张 flush 尾卡 | PASS |

### P0-2 异步标注状态机
| 文件 | 内容 | 结论 |
|---|---|---|
| `p0_2_success_path.json` | **成功路径补测**（实测方核对后补）：2 卡 pending→annotating→done（source=llm、字段非空）、检索命中新卡、flush on delete 1 卡 | PASS |
| `p0_2_verify_summary.json` | 失败路径 API 级：3 卡 failed→backfill→skip(2)、检索过滤 0 命中 | PASS（防御侧） |
| （探针）`p0_2_annotating_probe.py` 输出 | 进程内：annotating 可见(91s 挂起)、防重入、failed→attempts→skip | PASS |

### P1-3 版本日志
| 文件 | 内容 | 结论 |
|---|---|---|
| `p1_3_version_log_summary.json` | write/mkdir/restore 三时间戳 + snapshot + auto 摘要 + 按需注入 + 窗口参数 | PASS |

### P1-4 记忆召回
| 文件 | 内容 | 结论 |
|---|---|---|
| `p1_4_breath_retest.json` | **修复后复测**：10 查询 breath **10/10 命中（各 5 条）** + cards 10/10（10-20 条） | PASS |
| `p1_4_recall_summary.json` | 聊天召回修复后快照（auto_surface=true）：memory_hits 仍 0（架构性） | 见 §二结论 |
| `p1_4_recall_summary_prefix.json` | 聊天召回修复前快照（保留对比；breath 当时 500 系 bug 未修） | 对照 |
| （排查）`check_retrieval.py` / `check_breath_path.py` | 卡片检索与 breath 路径进程内排查 | 卡片召回健康 |

### P1-5 衰减
| 文件 | 内容 | 结论 |
|---|---|---|
| `p1_5_decay_summary.json` | 曲线(λ 精确吻合) + domain 差异 + touch 热 + 热加载 | PASS |

### 检索评分 v2（2026-08-15 新增）
| 文件 | 内容 | 结论 |
|---|---|---|
| `golden_regression.json` | Golden 回归 **13/13 PASS**（bucket_search/active_query/card_match 三 method，评分 v2 未破坏既有查询） | 回归护栏 |
| `retrieval_audit.json` | 检索审核清单：10 查询 top3 明细（供人工审核，不自动判 positive）+ 无词汇重叠对基线（减肥→0 命中 ✓ 基线成立；睡不好→7 命中，部分词素重叠非严格对） | 待人工审核 |
| `backup/score-v2-prebasis-2026-08-15-003838/` | `_score_card` v2 改前备份 | 可回滚 |

**评分 v2.1 定稿**（2026-08-15 参数扫描 + 用户拍板）：`_score_card` = 标题整体子串 +40 / 标题词 +15/词 / **正文词 +5/词封顶 30** / **正文整体子串 +20（不受封顶约束）** / ref+80；q-in-title 与逐词叠加非 max；单字查询跳过整体加成；门控与评分共用一次分词。
- 参数扫描证据：`test/output/scan_score_params/`（bonus×cap 全组合，5 次重跑确定性一致；bonus+20 为总命中率峰值 0.790，cap 无敏感度）
- 终版效果（top3 口径）：客户追加需求 0/5→**1/5**（gt 卡浮 top1）、周一计划 0/2→**1/2**、睡眠调整/甘特图/汇报会等保持 top1 真卡；golden 回归 13/13 保持全绿
- 备份：`backup/score-v2-prebasis-2026-08-15-003838/`（布尔55版）、`backup/score-v2.1-prebasis-2026-08-15-110212/`（v2 版）

### P2-6 记忆矛盾/因果（2026-08-15）
| 文件 | 内容 | 结论 |
|---|---|---|
| `p2_6_contradiction.json` | 同一对话状态变迁场景：负面断言→外部写入→版本日志注入→agent 判"说法已过时，a.md 已写入 ✅" | 变迁判定成立（人工确认）；superseded_by 结构化标记未实现（缺口） |

### P2-7 对话质量与成本（2026-08-15）
| 文件 | 内容 | 结论 |
|---|---|---|
| `p2_7_quality.json` | 8 轮场景（回访+新话题+溯源）：turn1 注入"跑步减脂进展"卡 → 回答精准引用（正样本）；turn2/4/6 回访轮 mem=0 无注入（负样本，聊天 surfacing 跨会话召回弱第三次复现）；成本 8 轮 35.7k tokens（avg 4.5k/轮） | 主观判定待人工 |

### 探索-8 对比评估（2026-08-15）
| 文件 | 内容 | 结论 |
|---|---|---|
| `explore8_comparison.md` | 客观对比数据（hold 1.75s/emerge 0.2s、13 工具、changelog 联动、双 transport）+ 4 项待人工判断（调试效率/记忆可视化/日常使用/流式体验）+ 踩坑记录 | 素材备齐，判断待人工 |

### T710 全量测试（2026-08-15：首轮模式对比 → 优化一轮）
| 文件 | 内容 |
|---|---|
| `t710/run_mixed.json` | **优化后混合模式终版**：test facts **63/65**、L1 切片 100%、L2 摘要 48.7%、陷阱 0 幻觉 + 7/7 不召回 + 10/10 应召回 |
| `t710/run_mixed_preopt.json` | 优化前备份（62/65，供对比） |
| `t710/run_text.json` | 纯检索模式（同 store，--eval-only）：test facts 57/65、应召回陷阱 6/10 |
| `t710/gate_scan.json` | **门控扫描终版**（①+②纯校准+③）：B 类浮现 73.9%@0.50（48/65）、A 类 100%@0.45、干扰占比 29.2%（5.83 卡/20） |
| `t710/score_data.json` | 原始分量（text_norm/raw 余弦/imp/rec），供离线扫描复算 |
| `t710/pure_cal_scan.json` | 纯校准参数扫描（40 组，importance 已按裁定移出检索分） |
| `t710/gate_curve_01.json` | **全门控 0–1 曲线**（21 档 × 6 序列：B/A 前后 + 干扰占比前后） |
| `t710/card_test_matrix.csv` | **每卡测试矩阵**（184 卡 × L1/L2/L3 门控/A 类/陷阱泄漏/干扰 各测试表现） |
| `t710/query_score_table.csv` | **每评分点明细表**（90 个评分点 × 最高卡/事实卡/噪声卡的编号+分数+命中词计算，事实卡分数与 gate_scan 口径一致，附「入候选并集」标志） |
| `t710/optimization_charts.html` | **图表交付**（lieflat-charts 模板：哑铃对比 + 全门控 0–1 折线 + 帕累托前沿） |
| `t710/reannotate_backup.json` / `reannotate_result.json` | ① 摘要规范重标注（183 卡）前后标题对照 |
| `t710/importance_result.json` | importance 回填（183 卡，LLM 1–10；供衰减差异化 D2 使用，不入检索分） |
| `t710/replay_checkpoint.json` | 回放断点（可续跑） |
| `test/compare_t710.py` / `score_pipeline.py` / `pure_cal_scan.py` / `gate_curve_01.py` / `card_test_matrix.py` | 分析/扫描工具 |

**关键结论**：
1. **切片 L1 覆盖率 100%**——v2.2 切片修复在 710 轮真实密度语料上零漏切
2. **embedding 价值量化**：混合 62 vs 纯检索 57（+5 事实）；无词汇重叠查询纯检索 0-0.33 → 混合 0.5-1.0
3. **优化一轮（①+②+③；④ importance 按裁定归衰减曲线）**：B 类浮现率 40.0%→**73.9%**@0.50（② 向量校准 0.15/0.65 为主因，① 支撑 L2）；A 类 100%@0.45；干扰占比 4.6%→29.2%（= 5.83 卡/20，帕累托前沿量化，可调门控换低噪）
4. 陷阱判定修正：不召回 = top-K 无泄漏实体词（"len(hits)==0" 判据因端点恒返 top-20 无效）；新评分下 S103/S107 泄漏消失
5. golden 回归 13/13 保持全绿；recency 权重按裁定暂不启用（机制保留）

### 检索测试降级声明（2026-08-15）
当前测试集（retrieval_audit/scan_score_params）**质量结论作废**（查询意图未定义 + gt 主观偏差），仅保留为**回归冒烟**（golden 13/13 + 无重叠对 + 评分不回归）；硬事实保留：v1 布尔 55 短路、fuzzy any-keyword 无门控、embedding 无重叠对 0→命中（0.519/0.370）。新测试方案（真实语料/查询/人工分级/NDCG@K）待用户输入后设计。

### embedding 启用与验证（2026-08-15）
| 项 | 结果 |
|---|---|
| .env 配置 | REVERIE_EMBEDDING_API_KEY/BASE_URL/MODEL 齐全；实测 dashscope text-embedding-v4 返回 1024 维 ✓ |
| config 启用 | embedding.enabled=true + ollama 开关关（云 API 不需要本地 ollama）；备份 backup/embedding-enable-prebasis-2026-08-15-110933/ |
| 向量回填 | test/backfill_card_embeddings.py：43 张可检索卡回填（text=title+summary+labels，与 annotate done 分支一致） |
| 无重叠对验证 | "减肥"→运动减脂周记 sim=0.519、"失眠"→减脂睡眠卡 0.370（embedding 关闭时 0 命中 → 开启后命中，**embedding 价值直接证据**） |
| top3 命中率 | 17/29（纯文本 v2.1）→ **19/29**（混合）：睡眠调整/日志改造/周一计划各 +1 |
| 已知问题 | ① embedding 首次启动后向量合并偶发不生效（"减肥"0 命中），重启 API 后正常——记录在案待观察；② "客户追加需求" 0/5：向量把 MCP hold 卡（需求调整记录/需求变更与延期等，内容为该查询最相关答案）顶上 top1-3，gt 标注未含 MCP 卡——待用户拍板是否补标 |

### 探索-8 MCP
| 文件 | 内容 | 结论 |
|---|---|---|
| `explore8_mcp_summary.json` | 13 工具 + hold→emerge 闭环 + 文件工具 + changelog | PASS |

## 二、关键结论速览

1. **P0-1**：v1 切片设计 5 个缺陷（shift 粘滞/长度双轨/区间漂移/尾部丢失/excerpt 冗余）→ v2.2 修复后 5 卡/26 轮、3/3 话题切换命中、区间连续。
2. **P0-2**：状态机实现；**成功路径（pending→annotating→done）与失败路径（failed→backfill→skip）双向验证 PASS**；检索侧只放行 done 卡；flush 落卡实证 3 张。
3. **P1-4 架构发现**：显式检索（breath 桶/链 + cards 卡片 + emerge）修复后 **10/10 全命中**；聊天自动浮现默认 `auto_surface_on_message=false`，且聊天 surfacing（bucket_mgr.search_for_surfacing）不浮现跨会话 live 卡（架构现状）；`active_memory_query` 修出 2 个真 bug（min_kw_ratio、bid 未定义）。
4. **探索-8**：Ember 本就是 FastMCP server（emerge/hold/trace/pulse/recall/tick），本轮补 5 个文件工具 + `__main__` transport 支持（stdio/streamable-http）；关键自检 PASS——hold 后 emerge 立即可见（记忆写入→检索变化闭环成立）。
5. **测试方法学教训**：PowerShell `Invoke-RestMethod` 在 GBK 控制台下会把中文查询体变 `??????` → 假 0 命中；中文 API 测试一律用 Python（UTF-8）客户端（本目录全部脚本已遵循）。

## 三、测试脚本（test/，可复跑）
`p0_1_slice_drive.py`（26 轮驱动）/ `p0_1_t4_continue.py`（重启续跑）/ `p0_1_flush_check.py`（flush 复测）/
`p0_2_annotating_probe.py`（状态机探针）/ `p0_2_verify.py`（API 级验证）/ `make_p02_config.py`（坏 LLM 配置生成）/
`p1_3_version_log_verify.py` / `p1_4_recall_experiment.py` / `p1_5_decay_verify.py` / `explore8_mcp_check.py` / `check_retrieval.py` / `analyze_run2.py`

## 四、代码改动（均已备份基线）
- 修改：`core/live_card_bridge.py`（v2.2 切片修复+flush）、`core/live_chain.py`（frozen 打包）、`core/chat_engine.py`（user_text）、`core/live_card_annotate.py`（P0-2 状态机）、`core/card_surfacing.py`（done 过滤）、`core/memory_query.py`（2 个 bug 修复）、`routers/chat.py`（DELETE flush）、`api.py`（backfill 调度）、`server.py`（MCP 文件工具+transport）、`config.ember.yaml`（3+1 个配置项）
- 备份：`backup/live-slice-fix-prebasis-2026-08-14-200836/`
