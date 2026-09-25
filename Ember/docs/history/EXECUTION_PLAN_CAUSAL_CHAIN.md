# EXECUTION_PLAN_CAUSAL_CHAIN — 卡片因果/事件链设计

> 状态：设计待执行（本方案只出文档，未动代码）
> 前置约束：**召回算法测试在另一侧进行中**，凡涉及检索/评分/注入路径的改动（阶段 2）必须等召回测试完成后执行；阶段 1 只碰标注流程，与召回无交集，可先行。
> 目标：给相关卡片建立"因果/事件链"，使拉取前置卡后，后置相关卡被联动提起，事实发展连成线。

---

## 一、现状盘点（可直接复用，无需新建）

| 现有资产 | 位置 | 说明 |
|---|---|---|
| 旧桶 `relations`（跨簇关联） | `bucket_manager.append_relations` + `sleep` | 幂等追加、去重、不自指；`network_graph`/`spreading_activation` 已消费为 `relation` 边（权重 1.0） |
| 卡片顺序链 | `prev_card_id`/`next_card_id` | `live_card_bridge`/`topic_slicer` 写入，仅连同一 segment_group 相邻片段 |
| 卡片网络图 | `network_graph.build_cognitive_network_graph` | 边类型 chain_next / source_shared / similarity（**无 relation 边**） |
| 激活扩散 | `spreading_activation.activate` | 命中种子沿边扩散到邻居 |
| 相邻拉起 | `card_surfacing._pull_adjacent` | 命中卡沿 prev/next 拉起（仅同链） |
| LLM 标注入口 | `live_card_annotate.annotate_card` | 已拿到新卡 title/summary/labels，是关系判定的天然挂点 |
| 通用卡存储 | `card_store.save(card: dict)` | dict 直写，**新增字段免改存储** |

**结论**：基础设施都在，缺的是——**CardStore 卡片没有 `relations` 字段，且网络图/扩散/拉起不消费它**。方案 = 把旧桶的 relations 机制"平移到卡片层 + 语义化类型 + 标注期自动生成"。

---

## 二、数据模型

卡片新增字段 `relations`（list），每条：

```json
{
  "relations": [
    {"to": "card_xxx", "type": "follows",    "note": "同一主体后续事件", "ts": "2026-08-15T..."},
    {"to": "card_yyy", "type": "supersedes", "note": "新事实取代旧断言", "ts": "..."}
  ]
}
```

**方向约定**：`A.relations = [{to: B, type: follows}]` 表示"事件链 A → B"（B 是 A 的后续）。
- 拉取 A：沿 `follows` 出边带出 B（"之后发生了什么"）
- 拉取 B：沿入边回溯 A（"这事之前是什么状态"）

**边类型（只三种，克制）**：

| type | 含义 | 例 |
|---|---|---|
| `follows` | 同一主体的时序发展 | 宠物A → 宠物B（"后来又养了一只"） |
| `supersedes` | 新事实推翻/更新旧断言 | 新排期卡 → 旧排期卡（承接 P2-6 缺口） |
| `related` | 弱关联兜底 | 同话题不同方面 |

**不做**：双向写（只存出边，入边靠检索时反向查）、权重字段（权重沿用 spreading_activation 配置，由边类型映射）、复杂图（不引入 neo4j 等，保持 JSON 内嵌）。

---

## 三、改动清单（按阶段，标注召回冲突）

### 阶段 1 — relations 自动生成（✅ 不碰检索/评分/注入，可先行）

| 文件 | 改动 | 召回冲突 |
|---|---|---|
| `core/live_card_annotate.py` | `annotate_card` 内、LLM 标注产出 title/summary/labels 后，**追加一步关系判定**：拉 top-N 候选旧卡 → 让 LLM 判断新卡与哪些旧卡有 follows/supersedes/related → 写入 `card["relations"]` 后一并 `store.save` | ❌ 无（只读 emerge 拉候选，不改检索逻辑） |
| `core/card_fields.py`（可选） | 若需要，加 `relations` 到卡片字段白名单/校验 | ❌ 无 |

**候选卡拉取**（判定输入）：`CardSurfacing.matching_cards(new_title+summary, limit=5~8)` 取语义最相近的旧卡（复用现有检索，只读不写）；再叠加同 `chain_id` 的 prev 卡。**只对"新卡 × ≤8 候选"做配对，不全局扫描**。

**LLM 判定 prompt 草案**（挂在 annotate 的 LLM 调用里，或作为独立轻调用）：

```
你判断"新卡片"与给定"候选旧卡片"之间的关系，只输出 JSON，不要 markdown：
{
  "relations": [
    {"to": "<候选卡id>", "type": "follows|supersedes|related", "note": "<≤20字原因>"}
  ]
}
规则：
- follows：新卡是候选卡所记事件的"后续发展/新进展"（同一件事/同一主体，时间在后）
- supersedes：新卡内容推翻了候选卡的旧结论/旧状态（旧卡过时）
- related：同一话题但无时序/因果，可选填
- 无关系则 relations: []
- 只对明确有关系的候选卡输出，宁缺毋滥
```

**落库**：判定结果合并进 `card["relations"]`，随 annotate 的最终 `store.save(card)` 一次性原子写入（复用现有原子落盘路径）。

### 阶段 2 — 联动提起（⚠️ 碰检索/注入，**等召回测试完成后执行**）

| 文件 | 改动 | 召回冲突 |
|---|---|---|
| `wander/network_graph.py` `build_cognitive_network_graph` | 卡片 `relations` 字段 → 新增 `relation` 边（映射权重，如 follows/supersedes=1.0，related=0.6，可进 config） | ⚠️ 网络图供 /api/network，非召回主路径，但属检索生态，建议同批测 |
| `wander/spreading_activation.py` | 卡片路径消费 `relations` 边（复用旧桶 relation 边逻辑） | ⚠️ 激活扩散影响检索排序 |
| `core/card_surfacing.py` | `_pull_adjacent` 或新增 `_pull_causal`：命中卡沿 `relations`（follows/supersedes 出边 + 反向入边）一跳展开，注入文本按 ts 排成"事件链" | ⚠️ **核心冲突**：改注入路径 |
| `core/memory_service.py`（emerge/breath_data） | emerge 结果附"因果链"（命中卡 + relations 一跳），或新工具 `recall_chain` | ⚠️ 改 emerge 输出 |

**事件链注入样式**（命中卡 A 后）：
```
【相关记忆】
- A（养了第一只猫）
  ↳ 后续：B（后来又养了只狗）← follows
```

### 阶段 3 — 接 P2-6 闭环（⚠️ 依赖阶段 2 的 supersedes 展开）

| 文件 | 改动 | 说明 |
|---|---|---|
| `core/live_card_annotate.py` / `memory_service._trace` | supersedes 边成为"结构化标记"：agent 判"旧断言过时"时写 supersedes 边，替代 P2-6 现在的"口头判定不落库" | 补 P2-6 缺口 |
| `core/card_surfacing.py` | 被 supersedes 的旧卡在注入时降权/标注"（已被更新）" | 派生"状态"，不单独存状态位 |

---

## 四、验收标准

1. **阶段 1**：造"宠物 A → 宠物 B"两步对话（或 hold 两张有因果的卡）→ 标注后第二张卡 `relations` 含 `{to: 卡A, type: follows}`；无关系的卡 `relations` 为空；不产生假关系（人工抽检 10 组）。
2. **阶段 2**：`emerge("宠物")` 或检索命中卡 A 后，注入/结果包含卡 B 及"后续"标注；命中卡 B 能回溯卡 A。
3. **阶段 3**：复现 P2-6 场景，agent 判"已过时"后旧卡被 supersedes 标记，下次检索旧卡带"（已被更新）"。
4. **回归护栏**：golden 13/13 保持全绿（阶段 1 不碰检索故必绿；阶段 2 改注入需重跑 golden + 无重叠对 + 审核清单）。

## 五、风险与决策点

1. **LLM 关系判定准确率**（最大风险）：误连（把无关卡连上）→ 事件链污染；漏连 → 没效果。缓解：候选 top-N 限制 + 严格 prompt + `宁缺毋滥` + 人工抽检；可加"仅 follows/supersedes 需要较高置信度，related 可宽松"。
2. **成本**：每张新卡多一次（或复用 annotate 调用）关系判定，token 增量小（≤8 候选摘要）。
3. **旧卡无 relations**：存量卡没有 relations，事件链对历史数据不可见——是否要一次离线回填（LLM 批量判定存量卡关系）？成本较高，建议先只对新卡生效，存量靠后续涌现。
4. **是否独立 edge store**：先内嵌 relations 字段（简单、免迁移）；若后续关系查询成为瓶颈，再抽独立 store。
5. **与 recall 测试的边界**：阶段 1 改 `live_card_annotate.py`（标注流程），标注只在切片后异步发生，**不影响检索评分/排序**；阶段 2 的 `card_surfacing.py`/`spreading_activation.py`/`memory_service.py` 是召回主路径，**必须等召回测试完成**。

---

## 六、执行顺序（给 Cursor 的摘要）

1. **现在可做**（不影响召回）：阶段 1 —— `live_card_annotate.py` 加 relations 判定 + 候选卡拉取 + 落库。
2. **召回测完后**：阶段 2 —— 网络图/扩散/相邻拉起消费 relations 边 + emerge 事件链注入。
3. **最后**：阶段 3 —— supersedes 接 P2-6 闭环。

> 本方案未改任何代码文件；执行后请回传 diff + 关系判定抽检结果，供审核。
