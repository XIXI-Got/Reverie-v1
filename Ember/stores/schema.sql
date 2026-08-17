-- ============================================================
-- Schema: Cognitive Pipeline Storage (schema.sql)
-- 认知管道存储层建表语句
--
-- 混合存储架构：
--   SQLite — 索引 + 结构化字段 + 检索
--   文件系统 — 完整 JSON 备份 + 原文
--
-- 文件目录结构：
--   cognitive/
--   ├── cognitive.db          (本 SQLite 数据库)
--   ├── events/{id}.json      (事件日志完整记录)
--   └── impressions/{uid}.json (印象记忆完整记录)
--
-- 认知卡片由 CardStore（buckets/cards/*.json）管理，不在此 schema。
-- ============================================================

-- ── 事件日志表 ─────────────────────────────────────────────
-- 每条用户交互记录一条。message 和 reply 存原文便于检索；
-- perception/decision 存 JSON 便于按情绪/策略筛选。

CREATE TABLE IF NOT EXISTS events (
    event_id    TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL,
    timestamp   TEXT NOT NULL,              -- ISO 8601
    category    TEXT NOT NULL DEFAULT 'personal'
                CHECK (category IN ('personal', 'technical', 'opinion', 'project')),
    importance  REAL NOT NULL DEFAULT 0.5,  -- 0~1

    message     TEXT NOT NULL DEFAULT '',   -- 用户消息原文（用于全文检索）
    reply       TEXT NOT NULL DEFAULT '',   -- 助手回复原文

    -- 感知/决策存 JSON，SQLite 直接支持 json_extract()
    perception_json TEXT NOT NULL DEFAULT '{}',
    decision_json   TEXT NOT NULL DEFAULT '{}',

    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_events_user_id ON events(user_id);
CREATE INDEX IF NOT EXISTS idx_events_timestamp ON events(timestamp);
CREATE INDEX IF NOT EXISTS idx_events_category ON events(category);
CREATE INDEX IF NOT EXISTS idx_events_importance ON events(importance);


-- ── 印象记忆 / 用户画像表 ──────────────────────────────────
-- 每个 user_id 只有一条记录。

CREATE TABLE IF NOT EXISTS impressions (
    user_id            TEXT PRIMARY KEY,

    name               TEXT,
    age                TEXT,
    gender             TEXT,
    occupation         TEXT,
    residence          TEXT,
    relationships_json TEXT NOT NULL DEFAULT '[]',
    pets_json          TEXT NOT NULL DEFAULT '[]',
    communication_style TEXT
                       CHECK (communication_style IN ('direct', 'detailed', 'casual', 'formal') OR communication_style IS NULL),

    core_values_json   TEXT NOT NULL DEFAULT '[]',
    recurring_topics_json TEXT NOT NULL DEFAULT '[]',

    content            TEXT,

    tech_stack_json    TEXT NOT NULL DEFAULT '[]',
    experience_level   TEXT,

    -- 项目状态（极简）
    project_name       TEXT,
    project_focus      TEXT,
    project_last_mentioned TEXT,

    -- 待办（最多 5 条）
    pending_todos_json TEXT NOT NULL DEFAULT '[]',

    confidence_scores_json TEXT NOT NULL DEFAULT '{}',

    last_updated       TEXT NOT NULL DEFAULT (datetime('now'))
);


-- ── 全文检索虚拟表 (FTS5) ─────────────────────────────────
-- 对 events.message + reply 做快速文本搜索。

CREATE VIRTUAL TABLE IF NOT EXISTS events_fts USING fts5(
    message,
    reply,
    content='events',
    content_rowid='rowid'
);

-- 触发器：自动同步 FTS 索引
CREATE TRIGGER IF NOT EXISTS events_ai AFTER INSERT ON events BEGIN
    INSERT INTO events_fts(rowid, message, reply) VALUES (new.rowid, new.message, new.reply);
END;

CREATE TRIGGER IF NOT EXISTS events_ad AFTER DELETE ON events BEGIN
    INSERT INTO events_fts(events_fts, rowid, message, reply) VALUES ('delete', old.rowid, old.message, old.reply);
END;

CREATE TRIGGER IF NOT EXISTS events_au AFTER UPDATE ON events BEGIN
    INSERT INTO events_fts(events_fts, rowid, message, reply) VALUES ('delete', old.rowid, old.message, old.reply);
    INSERT INTO events_fts(rowid, message, reply) VALUES (new.rowid, new.message, new.reply);
END;
