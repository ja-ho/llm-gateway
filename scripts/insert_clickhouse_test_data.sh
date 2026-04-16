#!/bin/bash
# ============================================================================
# Insert ClickHouse Test Data
# ============================================================================
# Purpose: Insert sample data for development and testing
#
# Usage:
#   ./scripts/insert_clickhouse_test_data.sh
# ============================================================================

set -e

echo "=========================================="
echo "Insert ClickHouse Test Data"
echo "=========================================="
echo ""

# Check if ClickHouse container is running
if ! docker ps | grep -q "llm-gateway-dev-clickhouse"; then
    echo "❌ ClickHouse container is not running!"
    exit 1
fi

# Function to run ClickHouse query
run_query() {
    docker exec llm-gateway-dev-clickhouse clickhouse-client --query "$1"
}

echo "📝 Inserting test data into llm_usage_logs..."

run_query "
INSERT INTO llm_gateway.llm_usage_logs
(timestamp, date, hour, event_type, user_id, group_id, group_name, role,
 agent_id, agent_name, agent_type, session_id, model,
 prompt_tokens, completion_tokens, total_tokens, latency_ms, estimated_cost,
 policy_mode, fallback_applied, original_model, rpm_throttled, metadata)
VALUES
    -- Test data 1: Claude Sonnet usage
    (
        now() - INTERVAL 1 HOUR,
        today(),
        toHour(now() - INTERVAL 1 HOUR),
        'llm_usage',
        'user_123',
        'group_456',
        'Engineering',
        'developer',
        'agent_789',
        'Code Assistant',
        'bash',
        'sess_abc123',
        'claude-sonnet-4',
        1000,
        500,
        1500,
        1200,
        0.045,
        'strict',
        0,
        '',
        0,
        '{}'
    ),
    -- Test data 2: GPT-4 with fallback
    (
        now() - INTERVAL 30 MINUTE,
        today(),
        toHour(now() - INTERVAL 30 MINUTE),
        'llm_usage',
        'user_456',
        'group_456',
        'Engineering',
        'developer',
        'agent_789',
        'Code Assistant',
        'bash',
        'sess_def456',
        'gpt-4o-mini',
        500,
        250,
        750,
        800,
        0.001,
        'fallback',
        1,
        'gpt-4o',
        0,
        '{}'
    ),
    -- Test data 3: Haiku usage
    (
        now() - INTERVAL 10 MINUTE,
        today(),
        toHour(now() - INTERVAL 10 MINUTE),
        'llm_usage',
        'user_789',
        'group_789',
        'Marketing',
        'user',
        'agent_101',
        'Content Writer',
        'general',
        'sess_ghi789',
        'claude-3-5-haiku-20241022',
        300,
        200,
        500,
        400,
        0.0005,
        'strict',
        0,
        '',
        0,
        '{}'
    )
"

echo "   ✓ Inserted 3 llm_usage_logs records"
echo ""

echo "📝 Inserting test data into session_events..."

run_query "
INSERT INTO llm_gateway.session_events
(timestamp, date, session_id, user_id, group_id, group_name, action,
 session_duration_ms, request_count, total_tokens, metadata)
VALUES
    (
        now() - INTERVAL 2 HOUR,
        today(),
        'sess_abc123',
        'user_123',
        'group_456',
        'Engineering',
        'session_start',
        NULL,
        NULL,
        NULL,
        '{}'
    ),
    (
        now() - INTERVAL 1 HOUR,
        today(),
        'sess_abc123',
        'user_123',
        'group_456',
        'Engineering',
        'session_end',
        3600000,
        25,
        50000,
        '{}'
    )
"

echo "   ✓ Inserted 2 session_events records"
echo ""

echo "📝 Inserting test data into audit_events..."

run_query "
INSERT INTO llm_gateway.audit_events
(timestamp, date, event_type, user_id, group_id, group_name, role, session_id,
 tool_name, decision, status, endpoint, method, status_code, latency_ms,
 prompt_length_chars, prompt_message_count, response_length_chars,
 user_agent, ip_address, metadata)
VALUES
    (
        now() - INTERVAL 1 HOUR,
        today(),
        'tool_permission',
        'user_123',
        'group_456',
        'Engineering',
        'developer',
        'sess_abc123',
        'bash',
        'allowed',
        'success',
        '',
        '',
        NULL,
        50,
        NULL,
        NULL,
        NULL,
        'Claude Code CLI',
        '192.168.1.100',
        '{}'
    ),
    (
        now() - INTERVAL 30 MINUTE,
        today(),
        'api_request',
        'user_456',
        'group_456',
        'Engineering',
        'developer',
        'sess_def456',
        '',
        '',
        'success',
        '/v1/chat/completions',
        'POST',
        200,
        1200,
        5000,
        3,
        2000,
        'curl/7.88.1',
        '192.168.1.101',
        '{}'
    )
"

echo "   ✓ Inserted 2 audit_events records"
echo ""

echo "📝 Inserting test data into code_activity..."

run_query "
INSERT INTO llm_gateway.code_activity
(timestamp, date, user_id, group_id, group_name, session_id, event_type, action,
 lines_added, lines_removed, lines_modified, files_changed, language,
 commit_hash, pr_number, repository, metadata)
VALUES
    (
        now() - INTERVAL 1 HOUR,
        today(),
        'user_123',
        'group_456',
        'Engineering',
        'sess_abc123',
        'code_modification',
        'file_edit',
        150,
        50,
        30,
        5,
        'python',
        '',
        NULL,
        'llm-gateway',
        '{}'
    ),
    (
        now() - INTERVAL 30 MINUTE,
        today(),
        'user_123',
        'group_456',
        'Engineering',
        'sess_abc123',
        'git_activity',
        'commit',
        150,
        50,
        30,
        5,
        'python',
        'abc123def456',
        NULL,
        'llm-gateway',
        '{}'
    )
"

echo "   ✓ Inserted 2 code_activity records"
echo ""

echo "📊 Current row counts:"
run_query "
    SELECT
        table,
        formatReadableQuantity(total_rows) as rows
    FROM system.tables
    WHERE database = 'llm_gateway'
      AND engine != 'Null'
      AND table NOT LIKE '%_mv'
    ORDER BY table
    FORMAT Pretty
"

echo ""
echo "✅ Test data inserted successfully!"
echo ""
echo "💡 Query examples:"
echo "   docker exec llm-gateway-dev-clickhouse clickhouse-client --query \"SELECT * FROM llm_gateway.llm_usage_logs FORMAT Pretty\""
echo "   docker exec llm-gateway-dev-clickhouse clickhouse-client --query \"SELECT date, group_id, sum(total_tokens) FROM llm_gateway.llm_usage_logs GROUP BY date, group_id FORMAT Pretty\""
echo ""
