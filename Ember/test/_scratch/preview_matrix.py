#!/usr/bin/env python3
"""预览 card_test_matrix.csv"""
import csv

rows = list(csv.DictReader(open('test/output/t710/card_test_matrix.csv', encoding='utf-8-sig')))
print('rows:', len(rows), flush=True)
print('columns:', list(rows[0].keys()), flush=True)
for r in rows[:8]:
    print(f"{r['card_id'][:12]} | {r['title'][:26]} | L1={r['L1_facts'] or '-'} | "
          f"L2={r['L2_pass'] or '-'} | L3={r['L3_gate_pass_050'] or '-'} | "
          f"noise={r['noise_hits_050']} | imp={r['importance']}", flush=True)
n_noise = sum(1 for r in rows if int(r['noise_hits_050']) > 0)
n_leak = sum(1 for r in rows if r['trap_leak'])
n_facts = sum(1 for r in rows if r['L1_facts'])
print('noise>0 cards:', n_noise, '| trap leak cards:', n_leak, '| fact cards:', n_facts, flush=True)
