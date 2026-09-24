# 语料与测试交接文档

> 用途：交给 Composer / Grok，用于继续语料校对、修订与后续测试优化。
> 说明：本文档只列「已完成 / 待校对 / 待做」，不包含具体修改动作。

---

## 一、已经处理好的内容

### 1. 语料（corpus）

- 12 个月语料：`Ember/test/corpus/M1_pilot.json` ~ `M12_pilot.json`。
- 规模：共 **3024 条消息 = 1512 轮**（每轮 user + ai 交替）；每月 252 条（126 轮 user + 126 轮 ai）。
- 时间线：M1 起始 **2026-03-01**，逐月递增，至 M12 结束 **2027-03-16**（约 12.5 个月），全局严格单调、无跨月重叠。
- 每轮已标记：
  - `turn_id`：格式 `TestYYYYMMDD-HHMM-序号-预留位`，例 `Test20260301-0630-001-000`（同分钟 user=001、ai=002）。
  - `timestamp`：例 `2026-03-01 06:30`。
- 后处理脚本：`Ember/test/_add_turnid.py`（标记时间戳 + turn_id，动态起始日期保证全局单调）。
- 注入：写入独立测试库 `test/data-memory-lab`（不会进真实记忆库）。`python test/inject_corpus.py --force`，或 `python test/memory_lab.py inject --force` 后 `python test/memory_lab.py serve`。开始时先写入测试标记（链标题 + 首节点）：**这不是真实记忆，是长记忆系统的测试语料。**

### 2. 深聊增强（长回复）

- 针对 fact 相关深聊点做了定点改写，保持 turn 号/角色/交替结构不变，只展开长回复。
- 改写数据：`Ember/test/deep_dive_replacements.json`、`deep_dive_replacements_b2.json`、`deep_dive_replacements_b3.json`。
- 应用脚本：`Ember/test/_deep_dive_apply.py`（幂等，按 `{month: {turn: {role: text}}}` 应用）。
- 效果（改写前 → 后）：user 平均 62.0→65.1 字；ai 平均 29.0→33.3 字；ai≥100字 20→88 条。

### 3. 角色与事实路径（prompts）

- 角色：`Ember/test/prompts/roles/shenyan.md`（用户「沈砚」）、`ai.md`（AI 角色）、`year_path.md`（全年事实路径）、`anti_compress.md`、`REMAKE_BRIEF.md`。
- 逐月生成 prompt：`Ember/test/prompts/M1.md` ~ `M12.md`。

### 4. Marks（测试对照表）

- `Ember/test/marks/M1.json` ~ `M12.json`，共 **59 条 fact**（M1–M11 各 5 条，M12 4 条）。
- 每条 fact 含：`id`、`text`（一句话事实）、`turns`（出现的轮次）、`note`（关键轮次/红线约束）。

### 5. QA 测试题（LoCoMo 格式）

- 最终数据集：`Ember/test/qa.json`，共 **125 题**（含 20 道联想）。
- 分类：单跳 / 时序 / 多跳 / 开放域 / 联想。
- 每题字段：
  - `question`（问题）
  - `answer`（参考答案）
  - `evidence`（原文片段 `quote` + `turn_id` + `offset`，脚本自动提取，非手抄）
  - `category`（单跳/时序/多跳/开放域）
  - `window_chars`（难度：evidence 距提问点的字符跨度，6141 ~ 148481，中位数 65048）
- 生成链路：
  - 题目源：`Ember/test/qa_questions.json`（手写，引用 fact+turn）。
  - 提取 evidence/偏移：`Ember/test/_qa_build.py`（产出 `qa_seed.json`）。
  - 算 window_chars + 出 `qa.json`：`Ember/test/_qa_finalize.py`。

---

## 二、需要校对的内容

1. **语料自然度**：后期月份（尤其 M9–M12）是否仍存在「不像人话」——回顾性复述、省略关键信息、莫名替别人补话、AI 过度应和。需逐月抽读，必要时返工。
2. **QA 的 question 与 evidence 对齐**：105 题里，`evidence.quote` 是否真的能回答 `question`；`answer` 是否准确对应原文（多跳题要看多个 evidence 是否都命中）。
3. **marks 的 turn 映射准确性**：每条 fact 的 `turns` 是否真的提到该事实；`note` 里标注「没写进对话 / 禁止写成 / 不当前奏介绍」的约束是否越界。
4. **turn_id 时间戳合理性**：部分月天数偏多（M10 49 天、M1 34 天、M3 43 天），需确认是否与「自然 8–12 个月」设定一致；天内时间跳跃是否自然。
5. **深聊改写后的事实覆盖**：改写文本变了之后，`marks` 里原 turn 是否还对得上该 fact（改写是否破坏了覆盖）。
6. **编码**：所有 JSON/MD 是否为 UTF-8（历史上工具曾落成 GBK，注意无乱码/`?`）。

---

## 三、后续需要做的内容

1. **Ember 检索评测**：`python test/memory_lab.py eval`（空库会先注入）。走 `CardSurfacing.matching_cards`，cutoff 只搜提问前的卡，用 `qa_score` 的 turn+keyword 打分。报告：`test/output/corpus_qa/ember_recall.md`。
2. **校对后回写**：根据第二节校对结果，修订语料与 `marks`，保持二者一致。
3. **参数调优**：根据评测结果调整检索/切片/打分参数（如 top_k、min_score、切片粒度）。
4. **（可交给 Composer/Grok）**：按校对反馈修订具体月份的语料文本。
