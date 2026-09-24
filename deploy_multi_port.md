# 多端口测试部署方案

---

## 架构

```
3 个 Ember 实例，3 个端口，3 份完全隔离的数据目录
正式数据不受任何影响
```

| 实例 | 端口 | 数据目录 | Config | 用途 |
|------|------|---------|--------|------|
| **Ember-prod** | 1314 | `Ember/buckets/` | `config.ember.yaml` | 正式使用，不参与测试 |
| **Ember-test-1** | 1315 | `Ember/test_buckets/exp1/` | `config.exp1.yaml` | L1 + L2 |
| **Ember-test-2** | 1316 | `Ember/test_buckets/exp2/` | `config.exp2.yaml` | L3 + L4 |
| **Ember-test-3** | 1317 | `Ember/test_buckets/exp3/` | `config.exp3.yaml` | L5 + L6 |

## 隔离原理

1. 每个测试实例有自己独立的 `buckets_dir`
2. `test_buckets/expN/` 下创建独立的 `bucket_meta.db`、`bucket_meta.db-shm`、`bucket_meta.db-wal`
3. 测试结束后可完全删除 `test_buckets/` 目录，不留任何残留
4. `Ember/buckets/`（正式数据）始终不受影响

## 测试流程（每一组的标准化操作）

```bash
# 1. 写入目标配置（改 expN 的 config）
# 2. 清理测试桶
python -c "import requests; requests.post('http://127.0.0.1:131X/api/memories/purge')"

# 3. 验证清空
python -c "import requests; r=requests.get('http://127.0.0.1:131X/api/memories',params={'limit':1}); assert r.json()['data']['total']==0"

# 4. 生成 test_data.json + 运行
cd tests\reverie_memory_test
python -u test_loop.py --data test_data.json --output results/exp_L1.json --reset --api-base http://127.0.0.1:131X

# 5. 校验结果
python -c "
import json
d = json.load(open('results/exp_L1.json'))
rr = d['recall_records']
tr = d['trap_records']
passed = sum(1 for r in rr if r['passed'])
halluc = sum(1 for r in tr if r['hallucinated'])
print(f'TEST: {passed}/{len(rr)} | Halluc: {halluc}/{len(tr)}')
"
```

## 为什么不会再产生索引残留

1. **物理隔离**：测试桶和正式桶是不同的目录，`bucket_meta.db` 也不同
2. **purge 递归清理**：`os.walk` 删除所有 .md 文件 + 重建空索引
3. **自动检测**：`BucketManager.__init__` 比较 file_count vs row_count，差异 >1.5x 自动 rebuild
4. **启动跳过 decay/dedup**：`skip_startup_cycle: true` + `run_on_startup: false`
5. **每次测试前清空验证**：purge 后 assert total==0

## 第一批并行（3 组，~2h）

```
端口 1315 → exp1 → L1 (纯模糊基线)
端口 1316 → exp2 → L2 (+ IDF加权)
端口 1317 → exp3 → L3 (+ TOP_K + embedding + clean)

同时启动，预计 2h 全部完成
```

## 第二批并行（3 组，~2h）

```
端口 1315 → exp1 → L4 (+ min_keyword_ratio)
端口 1316 → exp2 → L5 (+ proximity_bonus)
端口 1317 → exp3 → L6 (纯向量对照)

用第一批的 test_buckets 目录 purge 后复用
```

## 总计

```
4h 完成全部 6 组实验
无索引残留风险
正式数据完全不受影响
```