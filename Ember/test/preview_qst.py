#!/usr/bin/env python3
"""预览 query_score_table.csv 抽样行"""
import csv

rows = list(csv.DictReader(open('test/output/t710/query_score_table.csv', encoding='utf-8-sig')))
print('rows:', len(rows), flush=True)
for r in rows[:6] + rows[65:67] + rows[80:82]:
    print(f"\n[{r['评分点']}] ({r['类型']}) {r['查询'][:40]}", flush=True)
    print(f"  最高卡: {r['最高卡'][:110]}", flush=True)
    print(f"    命中: {r['最高卡命中'][:150]}", flush=True)
    print(f"  事实卡: {r['事实卡'][:110]} 浮现={r['事实卡浮现≥0.50']}", flush=True)
    print(f"    命中: {r['事实卡命中'][:150]}", flush=True)
    print(f"  噪声({r['噪声合计']}): {r['噪声卡1'][:120]}", flush=True)
    if r['噪声卡2']:
        print(f"         {r['噪声卡2'][:120]}", flush=True)
