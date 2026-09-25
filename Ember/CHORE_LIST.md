# 杂事清单（工程侧）

> 说明：本清单只列待办事项。**逐项完成后自行勾掉。**

---

## 1. 冲突确认 UI 待重做（后端路由缺失）

曾有的 `ConflictConfirmPanel` / `/api/conflicts/report` / `/api/facts/confirm` 前端半成品已退役（branch H2）。若要做矛盾确认，需先补 REST 再重做 UI。

---

## 2. 认知轨与卡轨合并（后续）

认知轨与 CardStore 双写同一对话；合并方向见 `docs/COGNITIVE_TRACK.md`（branch H5 仅加总闸与文档，未实施合并）。

---

## 3. 卡片归档策略待定（A6 备注）

CardStore 长期增长后的归档 / 压缩 / 冷存储策略尚未定稿；清理工单 A6 仅作记录，实现另开。

---

## 4. 测试目录历史脚本归档（建议）

`test/_scratch/` 已收纳一次性脚本；若仍有根目录散落 `.py`，继续迁入 `_scratch/` 或删除。

## 5. 备份目录清理（建议）

确认 `backup/`、`frontend-style-backup/` 是否仍需保留（工单 C 已删常见路径）。

## 6. 前端「Ripple v3」遗留（待确认）

确认 UI 是否仍有旧命名，需统一为 Ember。

---

（以上为建议/待确认项，可按需取舍。）
