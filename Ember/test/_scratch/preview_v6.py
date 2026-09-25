#!/usr/bin/env python3
"""v6 表格预览：F001 附近 + 关键行"""
import csv

rows = list(csv.DictReader(open('test/output/t710/query_score_table_v6.csv', encoding='utf-8-sig')))
want = ["F001", "F003", "F006", "F013", "F034", "C001", "A001", "A002", "A004"]
for r in rows:
    if r["评分点"] in want:
        print(f"\n[{r['评分点']}] {r['查询'][:36]}", flush=True)
        print(f"  检索关键词: {r['检索关键词']}", flush=True)
        print(f"  最高卡: {r['最高卡'][:64]} | =事实卡: {r['最高卡=事实卡']}", flush=True)
        print(f"  事实卡: {r['事实卡'][:64]} | 排名: {r['事实卡排名']} | top3: {r['事实卡在top3']} | ≥0.5: {r['事实卡浮现≥0.50']}", flush=True)
        if r["噪声卡1"]:
            print(f"  噪声1: {r['噪声卡1'][:100]}", flush=True)
