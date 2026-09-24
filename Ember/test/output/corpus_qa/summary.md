# 沈砚语料检索评测

注入路径：live_chain + LiveCardBridge（不经聊天 LLM）。1512 轮 → 55 张卡。
命中定义：`evidence.quote` 出现在 top-k 卡片正文/摘要里；多跳题要求全部 evidence 都命中。
cutoff：只检索 `node_end` 早于提问点的卡片（提问时刻可见记忆）。

标题两种设定：

| 标题 | cutoff recall@3 | 说明 |
|---|---|---|
| 占位「对话片段 · 节点a–b」 | **33/105 (31.4%)** | 第一次跑；标题无信息，排序主要靠正文 |
| 本地启发式（首句/抽词） | 23/105 (21.9%) | 第二次跑；标题常是天气/日常首句，人名标签互相抢分，比占位更差 |

L1 切片覆盖两次都是 **105/105**。瓶颈在检索排序，不在漏切。

下面是**第二次（启发式标题）**的明细。第一次占位标题的分层数字见文末。

## Cutoff（提问时刻）

- 卡片数 55 · 题数 105 · 耗时 29.3s · embed=False
- L1 切片覆盖（全部 evidence 都在某张卡正文里）：105/105 (100.0%)

| k | hit | recall |
|---|-----|--------|
| 1 | 8/105 | 7.6% |
| 3 | 23/105 | 21.9% |
| 5 | 36/105 | 34.3% |
| 10 | 49/105 | 46.7% |
| 20 | 71/105 | 67.6% |

### 按题型

| 题型 | n | @1 | @3 | @5 | @10 |
|---|---:|---:|---:|---:|---:|
| multi-hop | 25 | 0.0% | 0.0% | 0.0% | 4.0% |
| open-domain | 25 | 8.0% | 32.0% | 52.0% | 80.0% |
| single-hop | 30 | 16.7% | 33.3% | 46.7% | 53.3% |
| temporal | 25 | 4.0% | 20.0% | 36.0% | 48.0% |

### 按 window_chars

| 分层 | 范围 | n | @1 | @3 | @5 |
|---|---|---:|---:|---:|---:|
| near | <30k | 10 | 0.0% | 10.0% | 30.0% |
| mid | 30k–80k | 49 | 14.3% | 32.6% | 44.9% |
| far | >80k | 46 | 2.2% | 13.0% | 23.9% |

### recall@3 未命中（82）

- `Q002` [single-hop/mid] L1 ok ranks=[None] — 沈砚养的狗是什么品种？多大了？
- `Q003` [single-hop/mid] L1 ok ranks=[4] — 顾明澜的女朋友叫什么名字？做什么工作？
- `Q004` [single-hop/mid] L1 ok ranks=[15] — 王教授给沈砚派了什么新项目？
- `Q005` [single-hop/mid] L1 ok ranks=[4] — 沈砚今年一开始在纠结一个什么选择？
- `Q007` [single-hop/mid] L1 ok ranks=[20] — 苏晚现在在做什么工作？
- `Q009` [single-hop/mid] L1 ok ranks=[15] — 沈砚自学了哪些技术？
- `Q010` [single-hop/mid] L1 ok ranks=[10] — 陆衍最近为什么加班很多？
- `Q011` [single-hop/mid] L1 ok ranks=[None] — 沈砚复现一篇论文流程时遇到了什么问题？
- `Q012` [single-hop/mid] L1 ok ranks=[4] — 顾小满实验卡住时，沈砚帮了她什么？
- `Q014` [single-hop/mid] L1 ok ranks=[17] — 年糕六月份为什么又闹肚子？
- `Q015` [single-hop/mid] L1 ok ranks=[16] — 沈砚和陆衍讨论买房的结论是什么？
- `Q018` [single-hop/mid] L1 ok ranks=[None] — 江澈经常问沈砚什么问题？
- `Q019` [single-hop/mid] L1 ok ranks=[None] — 组里有人发了篇不错的文章时，沈砚是什么感受？
- `Q020` [single-hop/mid] L1 ok ranks=[None] — 沈砚八月份收到了什么？她是什么反应？
- `Q021` [single-hop/mid] L1 ok ranks=[4] — 苏晚是怎么劝沈砚去工业界的？
- `Q022` [single-hop/mid] L1 ok ranks=[9] — 顾明澜和林知夏在计划什么？沈砚怎么做的？
- `Q027` [single-hop/near] L1 ok ranks=[None] — 十二月份年糕怎么了？沈砚怎么应对？
- `Q028` [single-hop/near] L1 ok ranks=[14] — 沈砚的文章是什么时候重投的？
- `Q029` [single-hop/near] L1 ok ranks=[None] — 沈砚过年回了哪里？家人又问了什么？
- `Q030` [single-hop/near] L1 ok ranks=[None] — 沈砚二月份做了一个什么职业决定？
- `Q031` [temporal/mid] L1 ok ranks=[8] — 沈砚第一次开始纠结「留学术还是去工业界」，是在哪个月？
- `Q032` [temporal/near] L1 ok ranks=[8] — 沈砚最终决定「先留学术」是在哪个月？
- `Q033` [temporal/far] L1 ok ranks=[None, None] — 沈砚收到工业界面试邀约，是在「复现论文踩坑」之前还是之后？
- `Q034` [temporal/far] L1 ok ranks=[None, 13] — 年糕这一年身体出过几次问题？分别是什么时候？
- `Q036` [temporal/far] L1 ok ranks=[7, 5] — 顾小满的实验从「卡住」到「出结果」，中间跨了多久？
- `Q039` [temporal/far] L1 ok ranks=[4, 5] — 沈砚的妈妈身体，从出问题到好转，分别是什么时候？
- `Q040` [temporal/mid] L1 ok ranks=[16] — 陆衍赶建筑项目、加班很多，是在哪个月？
- `Q041` [temporal/far] L1 ok ranks=[17, 5] — 沈砚这一年对「去留」的纠结，最早和最晚的节点分别是什么？
- `Q042` [temporal/mid] L1 ok ranks=[8] — 沈砚「突然有到了某个阶段的感慨」是在什么时候？
- `Q043` [temporal/mid] L1 ok ranks=[14] — 沈砚和陈嘉树、苏晚的那次聚会，是在哪个月？
- `Q044` [temporal/mid] L1 ok ranks=[None] — 沈砚开始用 Git 管脚本，是在哪个月？
- `Q045` [temporal/mid] L1 ok ranks=[5] — 沈砚自学 Docker / SQL，是在哪个月？
- `Q046` [temporal/mid] L1 ok ranks=[18] — 江澈「进步很快」，沈砚是哪个月注意到的？
- `Q047` [temporal/mid] L1 ok ranks=[16] — 沈砚第一次回苏州看父母，是几月？
- `Q048` [temporal/mid] L1 ok ranks=[None] — 年糕「精神好、拍了不少照片」是在哪个月？
- `Q049` [temporal/mid] L1 ok ranks=[None] — 组里有人发文章、沈砚有点羡慕，是在哪个月？
- `Q050` [temporal/near] L1 ok ranks=[None] — 沈砚「倾向先留学术、但没拍板」这个阶段，最早出现在哪个月？
- `Q051` [temporal/mid] L1 ok ranks=[None] — 沈砚和陆衍「聊要不要年前订婚、没定」是在哪个月？
- `Q052` [temporal/near] L1 ok ranks=[None] — 沈砚「回头看这一年、觉得有长进」是在哪个月？
- `Q055` [temporal/mid] L1 ok ranks=[13, None] — 沈砚和陆衍这一年一共聊过几次「结婚/订婚」？最早一次是什么时候？
- … 另有 42 题

## Full dump（全年可见，上界）

- 卡片数 55 · 题数 105 · 耗时 28.6s · embed=False
- L1 切片覆盖（全部 evidence 都在某张卡正文里）：105/105 (100.0%)

| k | hit | recall |
|---|-----|--------|
| 1 | 7/105 | 6.7% |
| 3 | 20/105 | 19.1% |
| 5 | 29/105 | 27.6% |
| 10 | 42/105 | 40.0% |
| 20 | 60/105 | 57.1% |

### 按题型

| 题型 | n | @1 | @3 | @5 | @10 |
|---|---:|---:|---:|---:|---:|
| multi-hop | 25 | 0.0% | 0.0% | 0.0% | 4.0% |
| open-domain | 25 | 8.0% | 32.0% | 52.0% | 76.0% |
| single-hop | 30 | 13.3% | 23.3% | 26.7% | 36.7% |
| temporal | 25 | 4.0% | 20.0% | 32.0% | 44.0% |

### 按 window_chars

| 分层 | 范围 | n | @1 | @3 | @5 |
|---|---|---:|---:|---:|---:|
| near | <30k | 10 | 0.0% | 10.0% | 30.0% |
| mid | 30k–80k | 49 | 12.2% | 26.5% | 30.6% |
| far | >80k | 46 | 2.2% | 13.0% | 23.9% |

### recall@3 未命中（85）

- `Q001` [single-hop/mid] L1 ok ranks=[8] — 沈砚和陆衍是怎么认识的？在一起多久了？
- `Q002` [single-hop/mid] L1 ok ranks=[None] — 沈砚养的狗是什么品种？多大了？
- `Q003` [single-hop/mid] L1 ok ranks=[14] — 顾明澜的女朋友叫什么名字？做什么工作？
- `Q004` [single-hop/mid] L1 ok ranks=[None] — 王教授给沈砚派了什么新项目？
- `Q005` [single-hop/mid] L1 ok ranks=[13] — 沈砚今年一开始在纠结一个什么选择？
- `Q006` [single-hop/mid] L1 ok ranks=[14] — 陈嘉树建议沈砚考虑哪方面的机会？
- `Q007` [single-hop/mid] L1 ok ranks=[None] — 苏晚现在在做什么工作？
- `Q008` [single-hop/mid] L1 ok ranks=[11] — 沈砚的父母住在哪里？分别做什么工作？
- `Q009` [single-hop/mid] L1 ok ranks=[None] — 沈砚自学了哪些技术？
- `Q010` [single-hop/mid] L1 ok ranks=[None] — 陆衍最近为什么加班很多？
- `Q011` [single-hop/mid] L1 ok ranks=[None] — 沈砚复现一篇论文流程时遇到了什么问题？
- `Q012` [single-hop/mid] L1 ok ranks=[5] — 顾小满实验卡住时，沈砚帮了她什么？
- `Q014` [single-hop/mid] L1 ok ranks=[None] — 年糕六月份为什么又闹肚子？
- `Q015` [single-hop/mid] L1 ok ranks=[None] — 沈砚和陆衍讨论买房的结论是什么？
- `Q018` [single-hop/mid] L1 ok ranks=[None] — 江澈经常问沈砚什么问题？
- `Q019` [single-hop/mid] L1 ok ranks=[None] — 组里有人发了篇不错的文章时，沈砚是什么感受？
- `Q020` [single-hop/mid] L1 ok ranks=[None] — 沈砚八月份收到了什么？她是什么反应？
- `Q021` [single-hop/mid] L1 ok ranks=[6] — 苏晚是怎么劝沈砚去工业界的？
- `Q022` [single-hop/mid] L1 ok ranks=[10] — 顾明澜和林知夏在计划什么？沈砚怎么做的？
- `Q027` [single-hop/near] L1 ok ranks=[None] — 十二月份年糕怎么了？沈砚怎么应对？
- `Q028` [single-hop/near] L1 ok ranks=[14] — 沈砚的文章是什么时候重投的？
- `Q029` [single-hop/near] L1 ok ranks=[None] — 沈砚过年回了哪里？家人又问了什么？
- `Q030` [single-hop/near] L1 ok ranks=[None] — 沈砚二月份做了一个什么职业决定？
- `Q031` [temporal/mid] L1 ok ranks=[None] — 沈砚第一次开始纠结「留学术还是去工业界」，是在哪个月？
- `Q032` [temporal/near] L1 ok ranks=[8] — 沈砚最终决定「先留学术」是在哪个月？
- `Q033` [temporal/far] L1 ok ranks=[None, None] — 沈砚收到工业界面试邀约，是在「复现论文踩坑」之前还是之后？
- `Q034` [temporal/far] L1 ok ranks=[None, 13] — 年糕这一年身体出过几次问题？分别是什么时候？
- `Q036` [temporal/far] L1 ok ranks=[7, 5] — 顾小满的实验从「卡住」到「出结果」，中间跨了多久？
- `Q039` [temporal/far] L1 ok ranks=[4, 5] — 沈砚的妈妈身体，从出问题到好转，分别是什么时候？
- `Q040` [temporal/mid] L1 ok ranks=[None] — 陆衍赶建筑项目、加班很多，是在哪个月？
- `Q041` [temporal/far] L1 ok ranks=[18, 5] — 沈砚这一年对「去留」的纠结，最早和最晚的节点分别是什么？
- `Q042` [temporal/mid] L1 ok ranks=[8] — 沈砚「突然有到了某个阶段的感慨」是在什么时候？
- `Q043` [temporal/mid] L1 ok ranks=[15] — 沈砚和陈嘉树、苏晚的那次聚会，是在哪个月？
- `Q044` [temporal/mid] L1 ok ranks=[None] — 沈砚开始用 Git 管脚本，是在哪个月？
- `Q045` [temporal/mid] L1 ok ranks=[8] — 沈砚自学 Docker / SQL，是在哪个月？
- `Q046` [temporal/mid] L1 ok ranks=[None] — 江澈「进步很快」，沈砚是哪个月注意到的？
- `Q047` [temporal/mid] L1 ok ranks=[None] — 沈砚第一次回苏州看父母，是几月？
- `Q048` [temporal/mid] L1 ok ranks=[None] — 年糕「精神好、拍了不少照片」是在哪个月？
- `Q049` [temporal/mid] L1 ok ranks=[None] — 组里有人发文章、沈砚有点羡慕，是在哪个月？
- `Q050` [temporal/near] L1 ok ranks=[None] — 沈砚「倾向先留学术、但没拍板」这个阶段，最早出现在哪个月？
- … 另有 45 题

## 第一次跑（占位标题，cutoff）对照

| k | hit | recall |
|---|-----|--------|
| 1 | 15/105 | 14.3% |
| 3 | 33/105 | 31.4% |
| 5 | 40/105 | 38.1% |
| 10 | 51/105 | 48.6% |
| 20 | 73/105 | 69.5% |

按题型 @3：open-domain 52% · single-hop 36.7% · temporal 32% · multi-hop 4%。
按距离 @3：near 20% · mid 40.8% · far 23.9%。
任意一条 evidence 命中（recall_any@3）= 40/105 (38.1%)。
