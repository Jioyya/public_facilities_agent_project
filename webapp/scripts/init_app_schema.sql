-- webapp 专用表（app schema，与正式表 optimization.* / diagnostic.* 完全隔离）
-- 执行：psql "POSTGIS_CONN" -f webapp/scripts/init_app_schema.sql
-- 或由 backend 启动时自动执行（app/services/ensure_schema.py）

CREATE SCHEMA IF NOT EXISTS app;

-- 1) 用户表（登录注册门槛）
CREATE TABLE IF NOT EXISTS app.web_users (
    id            bigserial PRIMARY KEY,
    username      text UNIQUE NOT NULL,
    password_hash text NOT NULL,
    role          text NOT NULL DEFAULT 'user',   -- user | admin
    created_at    timestamptz DEFAULT now()
);

-- 2) web 在线计算结果表（列结构 = optimization.street_optimization_v2 全列 + 溯源列）
CREATE TABLE IF NOT EXISTS app.web_optimization_results (
    street_name text NOT NULL,
    facility_type text NOT NULL,
    method text NOT NULL,
    scenario_type text,
    n_new int,
    before_coverage numeric,
    after_coverage numeric,
    before_gini numeric,
    after_gini numeric,
    before_vulnerable numeric,
    after_vulnerable numeric,
    before_travel numeric,
    after_travel numeric,
    selected_json jsonb,
    constraints_json jsonb,
    audit_json jsonb,
    -- web 溯源列
    job_id text,
    user_id bigint,
    scenario_source text NOT NULL DEFAULT 'web',
    created_at timestamptz DEFAULT now(),
    PRIMARY KEY (street_name, facility_type, method, job_id)
);

-- 3) 政策规则工具草稿表（M4 占位：分句草稿 + 人工标注状态）
CREATE TABLE IF NOT EXISTS app.rules_ingest_drafts (
    id bigserial PRIMARY KEY,
    source_title text,
    raw_text text NOT NULL,
    clauses jsonb NOT NULL,          -- [{idx, text, status: pending|approved|rejected, rule_fields jsonb}]
    status text NOT NULL DEFAULT 'draft',  -- draft | annotated | imported
    created_by bigint,
    created_at timestamptz DEFAULT now()
);

-- 4) AI 助手对话历史（登录用户持久化；跨设备可见；按会话分组）
CREATE TABLE IF NOT EXISTS app.web_chat_messages (
    id bigserial PRIMARY KEY,
    user_id bigint NOT NULL,
    role text NOT NULL,              -- user | assistant
    text text NOT NULL,
    widgets jsonb,                   -- 图表卡片数据（assistant 消息可带）
    session_id text,                 -- 会话分组（一次打开 = 一个新会话）
    created_at timestamptz DEFAULT now()
);
ALTER TABLE app.web_chat_messages ADD COLUMN IF NOT EXISTS session_id text;
CREATE INDEX IF NOT EXISTS idx_web_chat_user
    ON app.web_chat_messages (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_web_chat_session
    ON app.web_chat_messages (user_id, session_id, created_at);

CREATE INDEX IF NOT EXISTS idx_web_opt_results_source
    ON app.web_optimization_results (scenario_source, created_at DESC);
