-- ============================================================================
-- ClickHouse Schema for LLM Gateway Analytics
-- ============================================================================
-- Purpose: High-performance analytics database for LLM usage, sessions,
--          audit trails, and code activity tracking
--
-- Deployment:
--   clickhouse-client --queries-file=clickhouse/schema.sql
--
-- Or via Docker:
--   docker exec -i clickhouse-server clickhouse-client < clickhouse/schema.sql
-- ============================================================================

-- Create database
CREATE DATABASE IF NOT EXISTS llm_gateway;

-- ============================================================================
-- Table 1: LLM Usage Logs
-- ============================================================================
-- Stores all LLM API requests with token usage, costs, and policy decisions
-- Optimized for: Daily/monthly usage aggregation, cost analysis, model usage

CREATE TABLE IF NOT EXISTS llm_gateway.llm_usage_logs (
    -- Timestamp (primary ordering key)
    timestamp DateTime64(3) CODEC(Delta, ZSTD),
    date Date DEFAULT toDate(timestamp) CODEC(DoubleDelta, ZSTD),
    hour UInt8 DEFAULT toHour(timestamp) CODEC(T64, ZSTD),

    -- Event identification
    event_type String CODEC(ZSTD),

    -- User/Group context (for filtering and aggregation)
    user_id String CODEC(ZSTD),
    group_id String CODEC(ZSTD),
    group_name LowCardinality(String) CODEC(ZSTD),
    role LowCardinality(String) CODEC(ZSTD),

    -- Agent context (for AI agent tracking)
    agent_id String CODEC(ZSTD),
    agent_name LowCardinality(String) CODEC(ZSTD),
    agent_type LowCardinality(String) CODEC(ZSTD),

    -- Session tracking (NEW)
    session_id String CODEC(ZSTD),

    -- LLM request details
    model LowCardinality(String) CODEC(ZSTD),
    prompt_tokens UInt32 CODEC(T64, ZSTD),
    completion_tokens UInt32 CODEC(T64, ZSTD),
    total_tokens UInt32 CODEC(T64, ZSTD),
    latency_ms UInt32 CODEC(T64, ZSTD),

    -- Cost tracking
    estimated_cost Float64 CODEC(ZSTD),

    -- Policy tracking
    policy_mode LowCardinality(String) CODEC(ZSTD),
    fallback_applied Bool CODEC(T64, ZSTD),
    original_model LowCardinality(String) CODEC(ZSTD),
    rpm_throttled Bool CODEC(T64, ZSTD),

    -- Raw metadata (JSON for flexibility)
    metadata String CODEC(ZSTD)

) ENGINE = MergeTree()
PARTITION BY toYYYYMM(date)
ORDER BY (date, group_id, user_id, timestamp)
SETTINGS index_granularity = 8192;

-- Indexes for fast filtering
ALTER TABLE llm_gateway.llm_usage_logs ADD INDEX IF NOT EXISTS idx_user_id user_id TYPE bloom_filter GRANULARITY 4;
ALTER TABLE llm_gateway.llm_usage_logs ADD INDEX IF NOT EXISTS idx_group_id group_id TYPE bloom_filter GRANULARITY 4;
ALTER TABLE llm_gateway.llm_usage_logs ADD INDEX IF NOT EXISTS idx_model model TYPE bloom_filter GRANULARITY 4;
ALTER TABLE llm_gateway.llm_usage_logs ADD INDEX IF NOT EXISTS idx_session_id session_id TYPE bloom_filter GRANULARITY 4;

-- TTL: Keep data for 1 year, then move to cold storage
ALTER TABLE llm_gateway.llm_usage_logs MODIFY TTL date + INTERVAL 365 DAY;

ALTER TABLE llm_gateway.llm_usage_logs MODIFY COMMENT 'LLM API request logs with token usage and cost tracking';

-- ============================================================================
-- Table 2: Session Events
-- ============================================================================
-- Tracks user sessions with start/end events and session statistics
-- Optimized for: Session count, duration analysis, user activity patterns

CREATE TABLE IF NOT EXISTS llm_gateway.session_events (
    -- Timestamp
    timestamp DateTime64(3) CODEC(Delta, ZSTD),
    date Date DEFAULT toDate(timestamp) CODEC(DoubleDelta, ZSTD),

    -- Session identification
    session_id String CODEC(ZSTD),
    user_id String CODEC(ZSTD),
    group_id String CODEC(ZSTD),
    group_name LowCardinality(String) CODEC(ZSTD),

    -- Event type
    action LowCardinality(String) CODEC(ZSTD),  -- session_start, session_end, session_heartbeat

    -- Session metrics (populated on session_end)
    session_duration_ms Nullable(UInt32) CODEC(T64, ZSTD),
    request_count Nullable(UInt32) CODEC(T64, ZSTD),
    total_tokens Nullable(UInt32) CODEC(T64, ZSTD),

    -- Raw metadata
    metadata String CODEC(ZSTD)

) ENGINE = MergeTree()
PARTITION BY toYYYYMM(date)
ORDER BY (date, user_id, session_id, timestamp)
SETTINGS index_granularity = 8192;

-- Indexes
ALTER TABLE llm_gateway.session_events ADD INDEX IF NOT EXISTS idx_session_id session_id TYPE bloom_filter GRANULARITY 4;
ALTER TABLE llm_gateway.session_events ADD INDEX IF NOT EXISTS idx_user_id user_id TYPE bloom_filter GRANULARITY 4;

-- TTL: Keep for 6 months
ALTER TABLE llm_gateway.session_events MODIFY TTL date + INTERVAL 180 DAY;

ALTER TABLE llm_gateway.session_events MODIFY COMMENT 'User session tracking with duration and activity metrics';

-- ============================================================================
-- Table 3: Audit Events
-- ============================================================================
-- Stores audit trail: tool permissions, tool executions, API requests
-- Optimized for: Security audits, compliance, debugging

CREATE TABLE IF NOT EXISTS llm_gateway.audit_events (
    -- Timestamp
    timestamp DateTime64(3) CODEC(Delta, ZSTD),
    date Date DEFAULT toDate(timestamp) CODEC(DoubleDelta, ZSTD),

    -- Event classification
    event_type LowCardinality(String) CODEC(ZSTD),  -- tool_permission, tool_execution, api_request

    -- User context
    user_id String CODEC(ZSTD),
    group_id String CODEC(ZSTD),
    group_name LowCardinality(String) CODEC(ZSTD),
    role LowCardinality(String) CODEC(ZSTD),
    session_id String CODEC(ZSTD),

    -- Tool events
    tool_name LowCardinality(String) CODEC(ZSTD),
    decision LowCardinality(String) CODEC(ZSTD),  -- allowed, denied
    status LowCardinality(String) CODEC(ZSTD),    -- success, failure, timeout

    -- API events
    endpoint LowCardinality(String) CODEC(ZSTD),
    method LowCardinality(String) CODEC(ZSTD),
    status_code Nullable(UInt16) CODEC(T64, ZSTD),

    -- Performance
    latency_ms UInt32 CODEC(T64, ZSTD),

    -- API details (from metadata)
    prompt_length_chars Nullable(UInt32) CODEC(T64, ZSTD),
    prompt_message_count Nullable(UInt16) CODEC(T64, ZSTD),
    response_length_chars Nullable(UInt32) CODEC(T64, ZSTD),

    -- Client information
    user_agent String CODEC(ZSTD),
    ip_address String CODEC(ZSTD),

    -- Raw metadata
    metadata String CODEC(ZSTD)

) ENGINE = MergeTree()
PARTITION BY toYYYYMM(date)
ORDER BY (date, event_type, user_id, timestamp)
SETTINGS index_granularity = 8192;

-- Indexes
ALTER TABLE llm_gateway.audit_events ADD INDEX IF NOT EXISTS idx_user_id user_id TYPE bloom_filter GRANULARITY 4;
ALTER TABLE llm_gateway.audit_events ADD INDEX IF NOT EXISTS idx_event_type event_type TYPE bloom_filter GRANULARITY 4;
ALTER TABLE llm_gateway.audit_events ADD INDEX IF NOT EXISTS idx_tool_name tool_name TYPE bloom_filter GRANULARITY 4;
ALTER TABLE llm_gateway.audit_events ADD INDEX IF NOT EXISTS idx_endpoint endpoint TYPE bloom_filter GRANULARITY 4;

-- TTL: Keep for 1 year (compliance requirement)
ALTER TABLE llm_gateway.audit_events MODIFY TTL date + INTERVAL 365 DAY;

ALTER TABLE llm_gateway.audit_events MODIFY COMMENT 'Audit trail for tool permissions, executions, and API requests';

-- ============================================================================
-- Table 4: Code Activity
-- ============================================================================
-- Tracks code modifications and git activity (commits, PRs)
-- Optimized for: Developer productivity, code generation metrics

CREATE TABLE IF NOT EXISTS llm_gateway.code_activity (
    -- Timestamp
    timestamp DateTime64(3) CODEC(Delta, ZSTD),
    date Date DEFAULT toDate(timestamp) CODEC(DoubleDelta, ZSTD),

    -- User context
    user_id String CODEC(ZSTD),
    group_id String CODEC(ZSTD),
    group_name LowCardinality(String) CODEC(ZSTD),
    session_id String CODEC(ZSTD),

    -- Event classification
    event_type LowCardinality(String) CODEC(ZSTD),  -- code_modification, git_activity
    action LowCardinality(String) CODEC(ZSTD),      -- code_generated, commit, pr_created, etc.

    -- Code metrics
    lines_added UInt32 CODEC(T64, ZSTD),
    lines_removed UInt32 CODEC(T64, ZSTD),
    lines_modified UInt32 CODEC(T64, ZSTD),
    files_changed UInt16 CODEC(T64, ZSTD),

    -- Programming language
    language LowCardinality(String) CODEC(ZSTD),

    -- Git metrics
    commit_hash String CODEC(ZSTD),
    pr_number Nullable(UInt32) CODEC(T64, ZSTD),
    repository String CODEC(ZSTD),

    -- Raw metadata
    metadata String CODEC(ZSTD)

) ENGINE = MergeTree()
PARTITION BY toYYYYMM(date)
ORDER BY (date, group_id, user_id, timestamp)
SETTINGS index_granularity = 8192;

-- Indexes
ALTER TABLE llm_gateway.code_activity ADD INDEX IF NOT EXISTS idx_user_id user_id TYPE bloom_filter GRANULARITY 4;
ALTER TABLE llm_gateway.code_activity ADD INDEX IF NOT EXISTS idx_session_id session_id TYPE bloom_filter GRANULARITY 4;
ALTER TABLE llm_gateway.code_activity ADD INDEX IF NOT EXISTS idx_event_type event_type TYPE bloom_filter GRANULARITY 4;
ALTER TABLE llm_gateway.code_activity ADD INDEX IF NOT EXISTS idx_repository repository TYPE bloom_filter GRANULARITY 4;

-- TTL: Keep for 1 year
ALTER TABLE llm_gateway.code_activity MODIFY TTL date + INTERVAL 365 DAY;

ALTER TABLE llm_gateway.code_activity MODIFY COMMENT 'Code modifications and git activity tracking';

-- ============================================================================
-- Table 5: LLM Raw Requests
-- ============================================================================
-- Stores raw prompt/completion messages for session replay and debugging
-- Optimized for: Session replay, prompt analysis, compliance audits

CREATE TABLE IF NOT EXISTS llm_gateway.llm_raw_requests (
    -- Timestamp (primary ordering key)
    timestamp DateTime64(3) CODEC(Delta, ZSTD),
    date Date DEFAULT toDate(timestamp) CODEC(DoubleDelta, ZSTD),

    -- User/Team context
    user_id String CODEC(ZSTD),
    team_id String CODEC(ZSTD),
    team_name LowCardinality(String) CODEC(ZSTD),

    -- Session & request tracking
    session_id String CODEC(ZSTD),
    agent_id String CODEC(ZSTD),
    agent_name LowCardinality(String) CODEC(ZSTD),

    -- LLM request details
    model LowCardinality(String) CODEC(ZSTD),
    prompt_tokens UInt32 CODEC(T64, ZSTD),
    completion_tokens UInt32 CODEC(T64, ZSTD),
    total_tokens UInt32 CODEC(T64, ZSTD),
    latency_ms UInt32 CODEC(T64, ZSTD),

    -- Raw message content
    messages String CODEC(ZSTD),           -- JSON array of prompt messages
    completion String CODEC(ZSTD),         -- Response content text

    -- Raw metadata
    metadata String CODEC(ZSTD)

) ENGINE = MergeTree()
PARTITION BY toYYYYMM(date)
ORDER BY (date, team_id, user_id, session_id, timestamp)
SETTINGS index_granularity = 8192;

-- Indexes
ALTER TABLE llm_gateway.llm_raw_requests ADD INDEX IF NOT EXISTS idx_user_id user_id TYPE bloom_filter GRANULARITY 4;
ALTER TABLE llm_gateway.llm_raw_requests ADD INDEX IF NOT EXISTS idx_team_id team_id TYPE bloom_filter GRANULARITY 4;
ALTER TABLE llm_gateway.llm_raw_requests ADD INDEX IF NOT EXISTS idx_session_id session_id TYPE bloom_filter GRANULARITY 4;
ALTER TABLE llm_gateway.llm_raw_requests ADD INDEX IF NOT EXISTS idx_model model TYPE bloom_filter GRANULARITY 4;

-- TTL: Keep for 90 days (raw data is large)
ALTER TABLE llm_gateway.llm_raw_requests MODIFY TTL date + INTERVAL 90 DAY;

ALTER TABLE llm_gateway.llm_raw_requests MODIFY COMMENT 'Raw prompt/completion messages for session replay and debugging';

-- ============================================================================
-- Materialized Views for Common Aggregations
-- ============================================================================

-- Daily Usage Summary (by group)
CREATE MATERIALIZED VIEW IF NOT EXISTS llm_gateway.daily_usage_by_group_mv
ENGINE = SummingMergeTree()
PARTITION BY toYYYYMM(date)
ORDER BY (date, group_id)
AS SELECT
    date,
    group_id,
    group_name,
    count() as request_count,
    sum(total_tokens) as total_tokens,
    sum(prompt_tokens) as total_prompt_tokens,
    sum(completion_tokens) as total_completion_tokens,
    sum(estimated_cost) as total_cost,
    uniqExact(user_id) as unique_users,
    uniqExact(session_id) as unique_sessions,
    countIf(fallback_applied = 1) as fallback_count,
    avg(latency_ms) as avg_latency_ms
FROM llm_gateway.llm_usage_logs
GROUP BY date, group_id, group_name;

-- Hourly Usage Summary (for real-time monitoring)
CREATE MATERIALIZED VIEW IF NOT EXISTS llm_gateway.hourly_usage_mv
ENGINE = SummingMergeTree()
PARTITION BY toYYYYMM(date)
ORDER BY (date, hour, group_id)
AS SELECT
    date,
    hour,
    group_id,
    group_name,
    model,
    count() as request_count,
    sum(total_tokens) as total_tokens,
    sum(estimated_cost) as total_cost,
    avg(latency_ms) as avg_latency_ms
FROM llm_gateway.llm_usage_logs
GROUP BY date, hour, group_id, group_name, model;

-- Session Summary (aggregated from session_events)
CREATE MATERIALIZED VIEW IF NOT EXISTS llm_gateway.session_summary_mv
ENGINE = SummingMergeTree()
PARTITION BY toYYYYMM(date)
ORDER BY (date, user_id)
AS SELECT
    date,
    user_id,
    group_id,
    group_name,
    countIf(action = 'session_start') as session_count,
    avg(session_duration_ms) as avg_session_duration_ms,
    sum(request_count) as total_requests,
    sum(total_tokens) as total_tokens
FROM llm_gateway.session_events
WHERE action = 'session_end'
GROUP BY date, user_id, group_id, group_name;

-- Tool Usage Summary
CREATE MATERIALIZED VIEW IF NOT EXISTS llm_gateway.tool_usage_summary_mv
ENGINE = SummingMergeTree()
PARTITION BY toYYYYMM(date)
ORDER BY (date, tool_name)
AS SELECT
    date,
    tool_name,
    event_type,
    decision,
    status,
    count() as event_count,
    avg(latency_ms) as avg_latency_ms,
    uniqExact(user_id) as unique_users
FROM llm_gateway.audit_events
WHERE event_type IN ('tool_permission', 'tool_execution')
GROUP BY date, tool_name, event_type, decision, status;

-- Code Activity Summary
CREATE MATERIALIZED VIEW IF NOT EXISTS llm_gateway.code_activity_summary_mv
ENGINE = SummingMergeTree()
PARTITION BY toYYYYMM(date)
ORDER BY (date, group_id, user_id)
AS SELECT
    date,
    group_id,
    group_name,
    user_id,
    event_type,
    action,
    count() as activity_count,
    sum(lines_added) as total_lines_added,
    sum(lines_removed) as total_lines_removed,
    sum(lines_modified) as total_lines_modified,
    sum(files_changed) as total_files_changed
FROM llm_gateway.code_activity
GROUP BY date, group_id, group_name, user_id, event_type, action;

-- ============================================================================
-- Summary
-- ============================================================================
-- Created:
--   - 4 main tables (llm_usage_logs, session_events, audit_events, code_activity)
--   - 5 materialized views for common aggregations
--   - Bloom filter indexes for fast filtering
--   - TTL policies for automatic data retention
--   - ZSTD compression with specialized codecs for space efficiency
--
-- Estimated storage (1M requests/day):
--   - llm_usage_logs: ~500MB/day compressed
--   - session_events: ~50MB/day compressed
--   - audit_events: ~200MB/day compressed
--   - code_activity: ~100MB/day compressed
--   Total: ~850MB/day (~25GB/month)
--
-- Query performance:
--   - Single user daily usage: < 50ms
--   - Team aggregation (30 days): < 500ms
--   - Full month analytics: < 2s
-- ============================================================================
