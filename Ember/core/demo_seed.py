# ============================================================
# Demo seed / clear for local UI testing (network, review, cards).
# Writes deterministic stub embeddings so the graph layout works without API keys.
# ============================================================

from __future__ import annotations

import json
import math
import os
import random
import sqlite3
from hashlib import md5
from typing import Any

MARKER = ".demo_seed_v1"
DEMO_EMBED_MODEL = "reverie-demo-stub"
DEMO_EMBED_DIM = 64

DEMO_MEMORIES: list[dict] = [
    {
        "name": "Python asyncio 要点",
        "domain": ["技术知识"],
        "tags": ["Python", "异步"],
        "importance": 7,
        "content": (
            "用户问：asyncio 里 event loop 和 task 有什么区别？\n"
            "回答：event loop 负责调度协程；Task 是把 coroutine 包装成可被 loop 追踪的对象，"
            "可用 gather 并发多个 I/O 任务。"
        ),
        "relate_to": ["REST API 设计原则", "Docker 部署备忘"],
    },
    {
        "name": "REST API 设计原则",
        "domain": ["技术知识"],
        "tags": ["API", "架构"],
        "importance": 8,
        "content": (
            "讨论 REST 资源命名、幂等 PUT、分页与错误码约定。"
            "建议用 422 表示校验失败，429 表示限流，并在响应体里给可机器读取的 error code。"
        ),
        "relate_to": ["Python asyncio 要点", "数据库索引基础"],
    },
    {
        "name": "数据库索引基础",
        "domain": ["技术知识"],
        "tags": ["数据库", "性能"],
        "importance": 7,
        "content": (
            "B+ 树索引适合范围查询；联合索引遵循最左前缀。"
            "写多读少的表要谨慎加索引，避免拖慢写入。"
        ),
        "relate_to": ["REST API 设计原则", "缓存与 CDN 简介"],
    },
    {
        "name": "缓存与 CDN 简介",
        "domain": ["技术知识"],
        "tags": ["缓存", "Web"],
        "importance": 6,
        "content": (
            "浏览器缓存看 Cache-Control；CDN 边缘节点缓存静态资源。"
            "API 响应可用 ETag 做条件请求，减少重复传输。"
        ),
        "relate_to": ["数据库索引基础", "Git 分支策略"],
    },
    {
        "name": "Git 分支策略",
        "domain": ["技术知识"],
        "tags": ["Git", "协作"],
        "importance": 6,
        "content": (
            "主分支保护 + feature 分支开发；PR 走 review。"
            "常用 git rebase 保持线性历史，发布前打 tag。"
        ),
        "relate_to": ["缓存与 CDN 简介", "机器学习入门问答"],
    },
    {
        "name": "机器学习入门问答",
        "domain": ["技术知识"],
        "tags": ["ML", "基础"],
        "importance": 5,
        "content": (
            "监督学习用标注数据；过拟合可用验证集早停或正则。"
            "特征工程仍重要，尤其在表格数据场景。"
        ),
        "relate_to": ["Git 分支策略", "Docker 部署备忘"],
    },
    {
        "name": "Docker 部署备忘",
        "domain": ["技术知识"],
        "tags": ["Docker", "部署"],
        "importance": 7,
        "content": (
            "多阶段构建缩小镜像；compose 编排 API + 数据库。"
            "生产环境用非 root 用户、只读根文件系统，并限制内存。"
        ),
        "relate_to": ["Python asyncio 要点", "机器学习入门问答"],
    },
    {
        "name": "周末读书会",
        "domain": ["个人记忆"],
        "tags": ["阅读", "社交"],
        "importance": 5,
        "valence": 0.7,
        "content": "和同事讨论《设计数据密集型应用》的复制与分区章节，约定下周继续。",
        "relate_to": ["数据库索引基础"],
    },
    {
        "name": "产品路线讨论",
        "domain": ["观点讨论"],
        "tags": ["产品", "规划"],
        "importance": 6,
        "content": (
            "观点：先做记忆检索质量，再扩展多模态。"
            "反对过早做复杂 agent 编排，避免维护成本失控。"
        ),
        "relate_to": ["REST API 设计原则", "周末读书会"],
    },
]

PENDING_KNOWLEDGE: list[dict] = [
    {
        "name": "向量数据库入门（待审核）",
        "domain": ["技术知识"],
        "tags": ["pending_review", "external", "tech", "向量"],
        "importance": 5,
        "source": "ingest:demo",
        "content": (
            "外部摘要：向量数据库用近似最近邻（ANN）检索 embedding。"
            "常见索引有 HNSW、IVF；需权衡召回率与延迟。"
        ),
    },
    {
        "name": "HTTP 缓存策略对比（待审核）",
        "domain": ["技术知识"],
        "tags": ["pending_review", "external", "tech", "Web"],
        "importance": 4,
        "source": "ingest:demo",
        "content": (
            "外部摘要：强缓存 max-age 与协商缓存 ETag/Last-Modified 可组合使用。"
            "敏感接口应禁止缓存或显式 no-store。"
        ),
    },
    {
        "name": "远程办公效率（待审核）",
        "domain": ["观点讨论"],
        "tags": ["pending_review", "external", "discussion"],
        "importance": 4,
        "source": "ingest:demo",
        "content": (
            "外部观点：固定深度工作时段 + 异步文档优先，可减少会议碎片。"
            "需团队约定响应 SLA。"
        ),
    },
]

CHAIN_TITLE = "演示对话：技术问答精选"
GROUP_ID = "mg_demo_qa"
GROUP_LABEL = "演示·知识问答"

_CLUSTER_BY_NAME: dict[str, int] = {
    "Python asyncio 要点": 0,
    "REST API 设计原则": 0,
    "数据库索引基础": 1,
    "缓存与 CDN 简介": 1,
    "Git 分支策略": 2,
    "机器学习入门问答": 3,
    "Docker 部署备忘": 2,
    "周末读书会": 1,
    "产品路线讨论": 4,
}


def marker_path(config: dict) -> str:
    buckets_dir = config.get("buckets_dir", "buckets")
    return os.path.join(buckets_dir, MARKER)


def read_marker(config: dict) -> dict | None:
    path = marker_path(config)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return None


def demo_status(config: dict) -> dict[str, Any]:
    meta = read_marker(config)
    if not meta:
        return {"present": False}
    return {
        "present": True,
        "seeded_at": meta.get("seeded_at"),
        "bucket_count": len(meta.get("bucket_ids") or []),
        "pending_count": len(meta.get("pending_ids") or []),
        "chain_id": meta.get("chain_id"),
        "group_id": meta.get("group_id"),
    }


def _demo_vector(name: str, cluster: int) -> list[float]:
    seed = int(md5(f"{name}:{cluster}".encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)
    vec = [0.0] * DEMO_EMBED_DIM
    base = (cluster % 7) * 8
    for i in range(min(8, DEMO_EMBED_DIM - base)):
        vec[base + i] = 0.75 + rng.uniform(0, 0.25)
    for i in range(DEMO_EMBED_DIM):
        if i < base or i >= base + 8:
            vec[i] += rng.uniform(-0.06, 0.06)
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def write_stub_embeddings(
    config: dict,
    ids_by_name: dict[str, str],
    extra_ids: list[str] | None = None,
) -> int:
    from utils import now_iso

    db_path = os.path.join(config["buckets_dir"], "embeddings.db")
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS embeddings (
            bucket_id TEXT PRIMARY KEY,
            embedding TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS embedding_metadata (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            model_name TEXT NOT NULL,
            dimension INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    ts = now_iso()
    count = 0
    for name, bid in ids_by_name.items():
        cluster = _CLUSTER_BY_NAME.get(name, 5)
        vec = _demo_vector(name, cluster)
        conn.execute(
            "INSERT OR REPLACE INTO embeddings (bucket_id, embedding, updated_at) VALUES (?, ?, ?)",
            (bid, json.dumps(vec), ts),
        )
        count += 1
    for bid in extra_ids or []:
        vec = _demo_vector(bid, 6)
        conn.execute(
            "INSERT OR REPLACE INTO embeddings (bucket_id, embedding, updated_at) VALUES (?, ?, ?)",
            (bid, json.dumps(vec), ts),
        )
        count += 1
    conn.execute(
        """
        INSERT OR REPLACE INTO embedding_metadata (id, model_name, dimension, created_at)
        VALUES (1, ?, ?, ?)
        """,
        (DEMO_EMBED_MODEL, DEMO_EMBED_DIM, ts),
    )
    conn.commit()
    conn.close()
    return count


def remove_stub_embeddings(config: dict, bucket_ids: list[str]) -> None:
    if not bucket_ids:
        return
    db_path = os.path.join(config["buckets_dir"], "embeddings.db")
    if not os.path.isfile(db_path):
        return
    conn = sqlite3.connect(db_path)
    placeholders = ",".join("?" * len(bucket_ids))
    conn.execute(f"DELETE FROM embeddings WHERE bucket_id IN ({placeholders})", bucket_ids)
    remaining = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]
    if remaining == 0:
        conn.execute("DELETE FROM embedding_metadata WHERE id = 1")
    conn.commit()
    conn.close()


async def repair_demo_embeddings(config: dict | None = None) -> dict[str, Any]:
    from utils import load_config

    config = config or load_config()
    meta = read_marker(config)
    if not meta:
        return {"status": "not_present", "message": "No demo marker found"}
    all_ids = list(meta.get("bucket_ids") or []) + list(meta.get("pending_ids") or [])
    count = write_stub_embeddings(config, {}, all_ids)
    return {"status": "ok", "embeddings_written": count, **demo_status(config)}


async def seed_demo(config: dict | None = None, force: bool = False) -> dict[str, Any]:
    from bucket_manager import BucketManager
    from chain_store import ChainStore
    from card_store import CardStore
    from memory_group_store import MemoryGroupStore, ensure_default_live_group
    from utils import load_config, now_iso

    config = config or load_config()
    buckets_dir = config.get("buckets_dir", "buckets")
    os.makedirs(buckets_dir, exist_ok=True)
    path = marker_path(config)

    if os.path.isfile(path) and not force:
        repair = await repair_demo_embeddings(config)
        repair["status"] = "already_present"
        repair["message"] = "Demo data already present; stub embeddings refreshed"
        return repair

    if force and os.path.isfile(path):
        await clear_demo(config)
        path = marker_path(config)

    bm = BucketManager(config)
    ids_by_name: dict[str, str] = {}

    for item in DEMO_MEMORIES:
        bid = await bm.create(
            content=item["content"],
            name=item["name"],
            domain=item["domain"],
            tags=item.get("tags", []),
            importance=item.get("importance", 5),
            valence=item.get("valence", 0.5),
            arousal=item.get("arousal", 0.35),
            bucket_type="dynamic",
            source="demo:seed",
        )
        ids_by_name[item["name"]] = bid

    for item in DEMO_MEMORIES:
        src = ids_by_name[item["name"]]
        targets = [ids_by_name[n] for n in item.get("relate_to", []) if n in ids_by_name]
        if targets:
            await bm.append_relations(src, targets)

    pending_ids: list[str] = []
    for item in PENDING_KNOWLEDGE:
        bid = await bm.create(
            content=item["content"],
            name=item["name"],
            domain=item["domain"],
            tags=item.get("tags", []),
            importance=item.get("importance", 4),
            bucket_type="dynamic",
            source=item.get("source", "ingest:demo"),
        )
        pending_ids.append(bid)

    chain_nodes: list[dict] = []
    ordered_names = [
        "Python asyncio 要点",
        "REST API 设计原则",
        "数据库索引基础",
        "缓存与 CDN 简介",
        "Git 分支策略",
        "机器学习入门问答",
        "Docker 部署备忘",
    ]
    for i, name in enumerate(ordered_names, start=1):
        bid = ids_by_name[name]
        item = next(m for m in DEMO_MEMORIES if m["name"] == name)
        chain_nodes.append({
            "index": i,
            "topics": item["domain"],
            "content": item["content"],
            "valence": item.get("valence", 0.5),
            "arousal": item.get("arousal", 0.35),
            "importance": item.get("importance", 5),
            "legacy_bucket_id": bid,
            "legacy_name": name,
            "source_round": i,
        })

    cs = ChainStore(config)
    chain_id = cs.save({
        "title": CHAIN_TITLE,
        "summary": "围绕后端与工程实践的问答片段，用于演示关系网络与记忆浮现。",
        "nodes": chain_nodes,
        "created": now_iso(),
    })

    card_store = CardStore(config)
    card_specs = [
        ("Python 与 API", ["Python asyncio 要点", "REST API 设计原则"], 1),
        ("数据与缓存", ["数据库索引基础", "缓存与 CDN 简介"], 2),
        ("协作与部署", ["Git 分支策略", "Docker 部署备忘"], 3),
    ]
    card_ids: list[str] = []
    for title, names, order in card_specs:
        node_order = [chain_nodes[ordered_names.index(n)]["index"] for n in names]
        cid = card_store.save({
            "title": title,
            "summary": f"演示卡片：{title}",
            "excerpt": "\n".join(
                next(m for m in DEMO_MEMORIES if m["name"] == n)["content"][:200]
                for n in names
            ),
            "category": "技术知识",
            "chain_id": chain_id,
            "node_order": node_order,
            "memory_group_id": GROUP_ID,
            "timeline_order": order,
            "segment_group": f"{chain_id}:{title}",
        })
        card_ids.append(cid)

    group_store = MemoryGroupStore(config)
    ensure_default_live_group(group_store)
    group = group_store.create(
        GROUP_LABEL,
        source_kind="import",
        source_ref="demo:seed",
        group_id=GROUP_ID,
    )
    group_store.register_chain(group["id"], chain_id)

    embed_count = write_stub_embeddings(config, ids_by_name, pending_ids)

    meta = {
        "version": 1,
        "seeded_at": now_iso(),
        "bucket_ids": list(ids_by_name.values()),
        "pending_ids": pending_ids,
        "chain_id": chain_id,
        "card_ids": card_ids,
        "group_id": group["id"],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    return {
        "status": "ok",
        "bucket_count": len(ids_by_name),
        "pending_count": len(pending_ids),
        "chain_id": chain_id,
        "card_count": len(card_ids),
        "group_id": group["id"],
        "embeddings_written": embed_count,
        "seeded_at": meta["seeded_at"],
    }


async def clear_demo(config: dict | None = None) -> dict[str, Any]:
    from bucket_manager import BucketManager
    from chain_store import ChainStore
    from card_store import CardStore
    from memory_group_store import MemoryGroupStore
    from utils import load_config

    config = config or load_config()
    meta = read_marker(config)
    if not meta:
        return {"status": "not_present", "message": "No demo marker found"}

    bm = BucketManager(config)
    all_ids = list(meta.get("bucket_ids") or []) + list(meta.get("pending_ids") or [])
    deleted_buckets = 0
    for bid in all_ids:
        try:
            if await bm.delete(bid):
                deleted_buckets += 1
        except Exception:
            pass

    cs = ChainStore(config)
    chain_id = meta.get("chain_id")
    if chain_id:
        try:
            cs.delete(chain_id)
        except Exception:
            pass

    card_store = CardStore(config)
    from ember_embedding import EmberEmbeddingStore
    ember_emb = EmberEmbeddingStore(config)
    for cid in meta.get("card_ids") or []:
        try:
            if card_store.delete(cid):
                try:
                    await ember_emb.delete(cid, "card")
                except Exception:
                    pass
        except Exception:
            pass

    group_store = MemoryGroupStore(config)
    gid = meta.get("group_id")
    if gid:
        gpath = group_store._path(gid)
        if os.path.isfile(gpath):
            try:
                os.remove(gpath)
            except OSError:
                pass

    remove_stub_embeddings(config, all_ids)

    path = marker_path(config)
    if os.path.isfile(path):
        os.remove(path)

    return {
        "status": "ok",
        "deleted_buckets": deleted_buckets,
        "removed_marker": True,
    }
