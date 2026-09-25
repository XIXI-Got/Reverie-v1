#!/usr/bin/env python3
"""从 config.ember.yaml 生成 P0-2 测试配置（坏 annotate model + 快速重试阈值）。"""
import io
import os
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
src_path = os.path.join(ROOT, "config.ember.yaml")
out_path = os.path.join(ROOT, "test", "config.test.p0_2.yaml")

with io.open(src_path, encoding="utf-8") as f:
    src = f.read()

src = src.replace('live_llm_annotate_model: ""', 'live_llm_annotate_model: "http://127.0.0.1:1/v1"')
src = src.replace("live_llm_max_attempts: 3", "live_llm_max_attempts: 2")
src = src.replace("live_llm_backfill_interval_min: 5", "live_llm_backfill_interval_min: 1")

with io.open(out_path, "w", encoding="utf-8") as f:
    f.write(src)

# 校验可解析 + 关键项生效
d = yaml.safe_load(src)
s = d["surfacing"]
print("surfacing keys:", {k: s[k] for k in ("live_llm_annotate_model", "live_llm_max_attempts", "live_llm_backfill_interval_min")})
print("OUT:", out_path)
