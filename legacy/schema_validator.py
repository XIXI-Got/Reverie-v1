#!/usr/bin/env python3
"""
Reverie Phase X — Schema Validator (Phase 0 产物)

纯设计阶段独立工具，不依赖主程序逻辑。
验证示例 bucket 文件是否符合 SCHEMA.md 定义的 x-1.0 规范。

用法:
    python schema_validator.py
    python schema_validator.py --config config.example.yaml --strict
    python schema_validator.py --examples docs/examples/buckets

退出码:
    0 - 全部通过
    1 - 存在错误
"""
import argparse
import sys
import re
from pathlib import Path
from datetime import datetime

try:
    import yaml
except ImportError:
    print("ERROR: pyyaml 未安装。请运行: pip install pyyaml", file=sys.stderr)
    sys.exit(2)

# ============================================================
# 规范定义（与 SCHEMA.md 保持同步，单源）
# ============================================================

REQUIRED_FIELDS = {
    "id", "name", "schema_version", "type",
    "domain", "tags",
    "valence", "arousal", "importance",
    "created", "last_active", "activation_count",
    "resolved", "digested"
}

OPTIONAL_FIELDS = {
    "model_valence", "last_decay", "pinned", "protected",
    "parent_id", "chunk_index", "chunk_count", "relations",
    "source", "source_ref", "language", "token_count"
}

ALLOWED_TYPES = {"dynamic", "permanent", "feel", "archived", "chunk"}
ALLOWED_LANGUAGES = {"zh-CN", "en", "mixed", "ja", "zh", "other"}
ALLOWED_SOURCES = {
    "claude-mcp", "import:claude-json", "import:chatgpt", "import:deepseek",
    "manual", "grow", "dream", "system"
}

ID_RE = re.compile(r"^[0-9a-f]{12}$")
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}([+-]\d{2}:\d{2}|Z)?$")

# ============================================================
# Frontmatter 提取（轻量，不强制依赖 python-frontmatter）
# ============================================================

def extract_frontmatter(text: str) -> dict:
    """从 Markdown 文本中提取第一个 YAML frontmatter 块。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    end = -1
    for i in range(1, min(len(lines), 80)):
        if lines[i].strip() == "---":
            end = i
            break
    if end == -1:
        return {}
    yaml_block = "\n".join(lines[1:end])
    try:
        data = yaml.safe_load(yaml_block) or {}
        return data if isinstance(data, dict) else {}
    except yaml.YAMLError as e:
        raise ValueError(f"YAML 解析失败: {e}")


# ============================================================
# 单个字段验证器
# ============================================================

def _iso_to_str(val) -> str:
    """把 yaml 自动解析的 datetime 或字符串统一转成带 T 的 ISO 字符串用于校验。"""
    if val is None:
        return ""
    if hasattr(val, "isoformat"):
        # datetime / date 对象
        s = val.isoformat()
        if " " in s:
            s = s.replace(" ", "T", 1)
        return s
    s = str(val).strip()
    if " " in s and "T" not in s.split("T")[0]:
        s = s.replace(" ", "T", 1)
    return s


def validate_bucket(meta: dict, filename: str, strict: bool = False) -> list[str]:
    errors = []
    warnings = []

    # 1. 必需字段
    for f in REQUIRED_FIELDS:
        if f not in meta:
            errors.append(f"缺少必需字段: {f}")

    if errors:
        return errors  # 早期退出

    # 2. ID 格式
    bid = str(meta.get("id", ""))
    if not ID_RE.match(bid):
        errors.append(f"id 格式非法 (期望 12 位小写 hex): {bid}")

    # 3. schema_version
    ver = meta.get("schema_version")
    if ver != "x-1.0":
        if strict:
            errors.append(f"schema_version 必须为 'x-1.0' (strict 模式): {ver}")
        else:
            warnings.append(f"schema_version = {ver} (非 x-1.0，宽松模式允许)")

    # 4. type
    btype = meta.get("type")
    if btype not in ALLOWED_TYPES:
        errors.append(f"type 非法: {btype}，允许: {ALLOWED_TYPES}")

    # 5. 情感坐标范围
    for fld in ("valence", "arousal"):
        try:
            v = float(meta.get(fld, -1))
            if not (0.0 <= v <= 1.0):
                errors.append(f"{fld} 超出 [0.0, 1.0] 范围: {v}")
        except (TypeError, ValueError):
            errors.append(f"{fld} 不是合法 float")

    # 6. importance
    try:
        imp = int(meta.get("importance", 0))
        if not (1 <= imp <= 10):
            errors.append(f"importance 超出 [1,10]: {imp}")
    except (TypeError, ValueError):
        errors.append("importance 不是合法 int")

    # 7. 时间格式与序
    created = _iso_to_str(meta.get("created"))
    last = _iso_to_str(meta.get("last_active"))
    if not ISO_RE.match(created):
        errors.append(f"created 非 ISO-8601: {created}")
    if not ISO_RE.match(last):
        errors.append(f"last_active 非 ISO-8601: {last}")
    try:
        cdt = datetime.fromisoformat(created.replace("Z", "+00:00"))
        ldt = datetime.fromisoformat(last.replace("Z", "+00:00"))
        if ldt < cdt:
            errors.append("last_active 早于 created")
    except Exception:
        errors.append("时间解析失败（ISO 格式问题）")

    # 8. 列表字段
    for lstfld in ("domain", "tags"):
        val = meta.get(lstfld, [])
        if not isinstance(val, list):
            errors.append(f"{lstfld} 必须是列表")
            continue
        for item in val:
            if not isinstance(item, str) or not item.strip():
                errors.append(f"{lstfld} 包含非法空字符串元素")

    # 9. Feel 特殊约束
    if btype == "feel":
        dom = meta.get("domain", [])
        if dom != []:
            errors.append("feel 类型 domain 必须为空列表 []")
        if meta.get("pinned") or meta.get("protected"):
            errors.append("feel 类型不得设置 pinned/protected")

    # 10. Chunk 特殊约束 (Phase X)
    if btype == "chunk":
        if not meta.get("parent_id"):
            errors.append("chunk 类型必须提供 parent_id")
        ci = meta.get("chunk_index")
        if ci is None or int(ci) < 0:
            errors.append("chunk 类型 chunk_index 必须 >= 0")

    # 11. Pinned 强制 importance=10
    if meta.get("pinned") or meta.get("protected"):
        if int(meta.get("importance", 0)) != 10:
            errors.append("pinned/protected 桶 importance 必须为 10")

    # 12. 可选字段白名单检查（防止未来字段污染）
    unknown = set(meta.keys()) - (REQUIRED_FIELDS | OPTIONAL_FIELDS)
    if unknown and strict:
        errors.append(f"发现未知字段 (strict 模式拒绝): {unknown}")

    # 13. language / source 枚举
    lang = meta.get("language")
    if lang and lang not in ALLOWED_LANGUAGES:
        warnings.append(f"language 非标准值: {lang}")

    src = meta.get("source")
    if src and src not in ALLOWED_SOURCES:
        warnings.append(f"source 非白名单值: {src}")

    # 收集警告（不计入 errors）
    for w in warnings:
        print(f"  [WARN] {filename}: {w}")

    return errors


# ============================================================
# Config 结构验证（Phase X 节）
# ============================================================

def validate_config(cfg: dict) -> list[str]:
    errors = []
    wf = cfg.get("weight_formula", {})
    required_wf_keys = [
        "version", "decay_lambda", "activation_power",
        "short_term_cutoff_days", "short_term_time_ratio",
        "long_term_emotion_ratio", "freshness_half_life_hours",
        "resolved_penalty", "digested_penalty",
        "urgency_arousal_threshold", "urgency_multiplier",
        "pinned_score", "permanent_score", "feel_score"
    ]
    for k in required_wf_keys:
        if k not in wf:
            errors.append(f"weight_formula 缺少键: {k}")

    # 简单数值检查
    if wf.get("short_term_time_ratio", 1.0) > 1.0:
        errors.append("short_term_time_ratio 应 <= 1.0")

    chunk = cfg.get("chunk", {})
    if not chunk.get("enabled", True):
        pass  # 允许关闭
    else:
        if chunk.get("max_tokens_per_chunk", 0) < 100:
            errors.append("chunk.max_tokens_per_chunk 过小 (<100)")
    # Phase 2: allow/validate new keys (max_chars, adjacent_window)
    if chunk.get("max_chars") is not None and int(chunk.get("max_chars", 0)) < 200:
        errors.append("chunk.max_chars 过小 (<200)")
    if "adjacent_window" in chunk and int(chunk.get("adjacent_window", 1)) < 0:
        errors.append("chunk.adjacent_window 不可为负")

    # Phase 2: dehydrator.enabled (bool, default false ok)
    dehy = cfg.get("dehydrator", {})
    if "enabled" in dehy and not isinstance(dehy["enabled"], bool):
        errors.append("dehydrator.enabled 必须为布尔值")

    # Phase 3: context_buffer (optional, for auto topic awakening)
    cb = cfg.get("context_buffer", {})
    if cb:
        try:
            ws = int(cb.get("window_size", 5))
            te = int(cb.get("trigger_every", 3))
            if ws < 1 or ws > 100:
                errors.append("context_buffer.window_size 建议范围 1~100")
            if te < 1 or te > 50:
                errors.append("context_buffer.trigger_every 建议范围 1~50")
        except (ValueError, TypeError):
            errors.append("context_buffer.window_size / trigger_every 必须为正整数")

    # Phase 4: wander (vector topic mixer) — optional section, all fields have safe defaults
    w = cfg.get("wander", {})
    if w:
        try:
            mi = float(w.get("min_interest", 0.3))
            md = float(w.get("min_idle_days", 3))
            ss = int(w.get("sample_size", 5))
            ns = float(w.get("noise_sigma", 0.01))
            mc = float(w.get("min_cosine", 0.55))
            if not (0.0 <= mi <= 1.0):
                errors.append("wander.min_interest 应在 [0,1] 范围")
            if md < 0:
                errors.append("wander.min_idle_days 不可为负")
            if ss < 1 or ss > 50:
                errors.append("wander.sample_size 建议 1~50")
            if ns < 0:
                errors.append("wander.noise_sigma 不可为负")
            if not (0.0 <= mc <= 1.0):
                errors.append("wander.min_cosine 应在 [0,1] 范围")
        except (ValueError, TypeError):
            errors.append("wander 各数值字段类型错误（interest/cosine 0~1，idle>=0，sample正整数）")

    # Phase 5: sleep (background clustering + cross-cluster relations) — optional, safe defaults
    s = cfg.get("sleep", {})
    if s:
        try:
            ct = float(s.get("cluster_threshold", 0.75))
            cct = float(s.get("cross_cluster_threshold", 0.70))
            mcs = int(s.get("min_cluster_size", 2))
            mcr = int(s.get("max_connections_per_run", 20))
            if not (0.0 <= ct <= 1.0):
                errors.append("sleep.cluster_threshold 应在 [0,1] 范围")
            if not (0.0 <= cct <= 1.0):
                errors.append("sleep.cross_cluster_threshold 应在 [0,1] 范围")
            if mcs < 1 or mcs > 100:
                errors.append("sleep.min_cluster_size 建议 1~100")
            if mcr < 1 or mcr > 200:
                errors.append("sleep.max_connections_per_run 建议 1~200")
        except (ValueError, TypeError):
            errors.append("sleep 各数值字段类型错误（threshold 0~1，min_cluster_size / max_connections 正整数）")

    # Phase 6: decay.domain_overrides (optional, e.g. news lambda higher)
    do = cfg.get("decay", {}).get("domain_overrides", {}) or {}
    if do:
        try:
            for dom, ov in do.items():
                if isinstance(ov, dict) and "lambda" in ov:
                    lam = float(ov["lambda"])
                    if not (0.01 <= lam <= 1.0):
                        errors.append(f"decay.domain_overrides.{dom}.lambda 建议在 0.01~1.0 范围（news 推荐 0.10-0.20）")
        except (ValueError, TypeError):
            errors.append("decay.domain_overrides.*.lambda 必须为浮点数")

    # Phase 7: retrieval (optional; bm25_weight 0-1, gamma/context_weight 0-1, bool flag)
    ret = cfg.get("retrieval", {}) or {}
    if ret:
        try:
            bw = float(ret.get("bm25_weight", 0.3))
            if not (0.0 <= bw <= 1.0):
                errors.append("retrieval.bm25_weight 应在 [0.0, 1.0] 范围（推荐 0.2~0.5）")
            rg = float(ret.get("recency_gamma", 0.1))
            if not (0.0 <= rg <= 2.0):
                errors.append("retrieval.recency_gamma 建议在 [0.0, 2.0] 范围（0.05~0.2 常见）")
            cw = float(ret.get("context_weight", 0.3))
            if not (0.0 <= cw <= 1.0):
                errors.append("retrieval.context_weight 应在 [0.0, 1.0] 范围")
            # use_context_by_default bool — just check type if present
            if "use_context_by_default" in ret and not isinstance(ret["use_context_by_default"], bool):
                errors.append("retrieval.use_context_by_default 必须为布尔值")
        except (ValueError, TypeError):
            errors.append("retrieval 各数值字段类型错误（权重 0~1，gamma 浮点）")

    return errors


# ============================================================
# 主流程
# ============================================================

def main():
    parser = argparse.ArgumentParser(description="Reverie Phase X Schema Validator")
    parser.add_argument("--examples", default="docs/examples/buckets",
                        help="示例 bucket 目录")
    parser.add_argument("--config", default="config.example.yaml",
                        help="要校验的 config 文件路径")
    parser.add_argument("--strict", action="store_true",
                        help="严格模式（拒绝非 x-1.0、未知字段等）")
    args = parser.parse_args()

    print("=" * 60)
    print("Reverie Phase X Schema Validator (v0.1 - Phase 0)")
    print(f"Schema: x-1.0 | Strict: {args.strict}")
    print("=" * 60)

    examples_dir = Path(args.examples)
    if not examples_dir.exists():
        print(f"[FAIL] 示例目录不存在: {examples_dir}")
        sys.exit(1)

    bucket_files = sorted(examples_dir.glob("*.md"))
    if not bucket_files:
        print(f"[WARN] {examples_dir} 下没有 .md 文件")
        sys.exit(1)

    total_errors = 0
    passed = 0

    print(f"\n[BUCKETS] 验证 Bucket 示例 ({len(bucket_files)} 个)...\n")

    for fpath in bucket_files:
        try:
            content = fpath.read_text(encoding="utf-8")
            meta = extract_frontmatter(content)
            errs = validate_bucket(meta, fpath.name, strict=args.strict)
            if errs:
                total_errors += len(errs)
                print(f"[FAIL] {fpath.name}")
                for e in errs:
                    print(f"   - {e}")
            else:
                passed += 1
                print(f"[PASS] {fpath.name}  (type={meta.get('type')}, schema={meta.get('schema_version')})")
        except Exception as ex:
            total_errors += 1
            print(f"[FAIL] {fpath.name}  解析异常: {ex}")

    # Config 校验
    print(f"\n[CONFIG] 验证 Config 结构 ({args.config})...\n")
    cfg_path = Path(args.config)
    if cfg_path.exists():
        try:
            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
            cfg_errs = validate_config(cfg)
            if cfg_errs:
                total_errors += len(cfg_errs)
                print(f"[FAIL] {cfg_path.name}")
                for e in cfg_errs:
                    print(f"   - {e}")
            else:
                print(f"[PASS] {cfg_path.name}  (weight_formula + chunk 节完整)")
        except Exception as ex:
            total_errors += 1
            print(f"[FAIL] {cfg_path.name}  解析失败: {ex}")
    else:
        print(f"[WARN] Config 文件不存在，跳过: {cfg_path}")

    # 总结
    print("\n" + "=" * 60)
    print(f"验证完成: {passed}/{len(bucket_files)} buckets 通过, 累计错误 {total_errors}")
    if total_errors == 0:
        print("[SUCCESS] 所有示例文件通过 Phase X (x-1.0) Schema 校验！")
        print("   可作为后续 Phase 1+ 实现的黄金标准。")
        sys.exit(0)
    else:
        print("[ERROR] 存在校验失败，请对照 SCHEMA.md 修复。")
        sys.exit(1)


if __name__ == "__main__":
    main()
