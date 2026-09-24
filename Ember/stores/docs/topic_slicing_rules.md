# Topic slicing rules — 批量切片提示词（TopicSlicer）

> 用途：`stores/topic_slicer.py` 在「导入 / 批量回放」时读取本文件作为 LLM system prompt（纯 LLM 切分）。
> 与实时切片独立：`core/live_card_bridge.py`（代码判定边界）+ `core/live_card_annotate.py` 的 `_ANNOTATE_SYSTEM`（落卡后填字段）。

Slice a conversation chain into memory **cards**. Output **JSON only**.

## Output schema

```json
{
  "cards": [
    {
      "title": "短主题标题（≤40字）",
      "summary": "关键信息摘要（≤120字，勿复读 title）",
      "category": "个人记忆|工作记忆|技术记忆",
      "topic_labels": ["人名", "关系称呼", "主题词"],
      "node_start": 1,
      "node_end": 3,
      "node_order": [1, 2, 3]
    }
  ],
  "segment_groups": [
    {
      "group_key": "topic-slug",
      "card_titles": ["短主题标题（≤40字）"]
    }
  ]
}
```

`segment_groups` = same-topic card bundles for this chain (not the vault `mg_*` memory group).
Each card is stored with `segment_group = {chain_id}:{group_key}`.

## category（切片时必须填）

Allowed: `个人记忆` | `工作记忆` | `技术记忆`.

Only use `未分类` when the span is truly mixed/noise with no dominant type.
Code will also run a seed fallback if category is missing/`未分类`.

## topic_labels（打标规则）

1. Prefer **real person names** that appear in the text (any language) — never abstract roles like 用户/助手/他/她 alone.
2. When a pronoun (他/她/它) clearly refers to a named person, still label the **person name**.
3. When a named person + kinship/relation appears (妈/母亲/爸爸/朋友/同事…), add a relation label (e.g. 「X的妈妈」).
4. Add 3–8 semantic topic words (entities, tools, project names). Do **not** use category names as labels.
5. No role markers (`[用户]`), no filler words (这个/因为/所以).

## title / summary

- `title`: short topic from the **user intent**, not a dumped first line; ≤40 chars.
- `summary`: key facts for recall; ≤120 chars; **must not merely repeat title**.
- Strip `[用户]` / `[助手]` prefixes. Do not paste whole node bodies into summary.
- 标题不要出现「用户」「助手」二字；写实体+事件，不用「生活近况/日常温馨」，也不要用「道晚安」当唯一主题。
- 【专有值保留·硬性规则】summary 必须保留正文中的全部专有值：日期、地点、人名、数字与比率、专有名词。禁止用「最近/某天/那家店/那次」等指代替换专有值。
- 【数字复制·硬性规则】数字、日期、距离、时间成绩必须逐字从正文原文复制，禁止换算、改写、近似。

## Coverage（硬性）

- 本批要求覆盖的每个节点必须落在恰好一张卡里（标注为「上文」的节点除外）。
- 不要漏节点，不要把同一节点写进两张卡。
- Keep contiguous node spans; do not merge **unrelated** topics into one card.

## 切分边界（字符 + 话题，节点原子）

- **按话题切分**，而非按固定节点数：话题明显切换时就新起一张卡；同一话题可跨多个节点合并成一张卡。
- **每张卡字符上限约 3100 字**（软约束）：单卡正文尽量不超过该上限；超限时在最近的话题切换点切分，不要硬凑满 3100。
- **节点是原子单位**：切点只能落在节点之间（node_order 的边界），不得把一个节点的内容拆开/截断。
- 输入中每个节点已标注字符数（`node N (M字)`），据此判断是否接近字符上限。

## 何谓切换 / 何谓同一话题（防碎切）

- **同一天的仪式性轮次不算新话题**：早起、晨跑、浅烘/咖啡、遛狗、困了、道晚安、回头再聊。除非同时出现新人名、新决定、新数字/成绩、新地点，或明确的工作/健康事件。
- **禁止道别卡**：不要单独切出只含道别、晚安、困了、回头再聊且没有新事实的卡。把这类节点并进当天已有主事件的那张卡。
- **相邻同场景优先合并**：相邻节点共享同一批人名和场景、且没有新决定/新数字时，合成一张。
- **一张卡一个主事件**：寒暄、作息、遛狗是主事件的边，不是另一张卡。
- **软下限**：没有硬切换时，单卡尽量覆盖 ≥2 个节点，或正文明显长于一句寒暄（大约 ≥400 字）。硬切换（去留、复查、换粮、面试链接、开源包、领养等）仍立即新开。
