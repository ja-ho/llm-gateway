@echo off
REM ============================================================================
REM Insert ClickHouse Test Data (Windows)
REM ============================================================================
REM Purpose: Insert sample data for development and testing
REM
REM Usage:
REM   scripts\insert_clickhouse_test_data.bat
REM ============================================================================

echo ==========================================
echo Insert ClickHouse Test Data
echo ==========================================
echo.

REM Check if ClickHouse container is running
docker ps | findstr "llm-gateway-dev-clickhouse" >nul 2>&1
if errorlevel 1 (
    echo ClickHouse container is not running!
    exit /b 1
)

echo Inserting test data into llm_usage_logs...
docker exec llm-gateway-dev-clickhouse clickhouse-client --query "INSERT INTO llm_gateway.llm_usage_logs (timestamp, date, hour, event_type, user_id, group_id, group_name, role, agent_id, agent_name, agent_type, session_id, model, prompt_tokens, completion_tokens, total_tokens, latency_ms, estimated_cost, policy_mode, fallback_applied, original_model, rpm_throttled, metadata) VALUES (now() - INTERVAL 1 HOUR, today(), toHour(now() - INTERVAL 1 HOUR), 'llm_usage', 'user_123', 'group_456', 'Engineering', 'developer', 'agent_789', 'Code Assistant', 'bash', 'sess_abc123', 'claude-sonnet-4', 1000, 500, 1500, 1200, 0.045, 'strict', 0, '', 0, '{}'), (now() - INTERVAL 30 MINUTE, today(), toHour(now() - INTERVAL 30 MINUTE), 'llm_usage', 'user_456', 'group_456', 'Engineering', 'developer', 'agent_789', 'Code Assistant', 'bash', 'sess_def456', 'gpt-4o-mini', 500, 250, 750, 800, 0.001, 'fallback', 1, 'gpt-4o', 0, '{}'), (now() - INTERVAL 10 MINUTE, today(), toHour(now() - INTERVAL 10 MINUTE), 'llm_usage', 'user_789', 'group_789', 'Marketing', 'user', 'agent_101', 'Content Writer', 'general', 'sess_ghi789', 'claude-3-5-haiku-20241022', 300, 200, 500, 400, 0.0005, 'strict', 0, '', 0, '{}')"
echo   Inserted 3 llm_usage_logs records
echo.

echo Inserting test data into session_events...
docker exec llm-gateway-dev-clickhouse clickhouse-client --query "INSERT INTO llm_gateway.session_events (timestamp, date, session_id, user_id, group_id, group_name, action, session_duration_ms, request_count, total_tokens, metadata) VALUES (now() - INTERVAL 2 HOUR, today(), 'sess_abc123', 'user_123', 'group_456', 'Engineering', 'session_start', NULL, NULL, NULL, '{}'), (now() - INTERVAL 1 HOUR, today(), 'sess_abc123', 'user_123', 'group_456', 'Engineering', 'session_end', 3600000, 25, 50000, '{}')"
echo   Inserted 2 session_events records
echo.

echo Current row counts:
docker exec llm-gateway-dev-clickhouse clickhouse-client --query "SELECT table, formatReadableQuantity(total_rows) as rows FROM system.tables WHERE database = 'llm_gateway' AND engine != 'Null' AND table NOT LIKE '%%_mv' ORDER BY table FORMAT Pretty"
echo.

echo Test data inserted successfully!
echo.
echo Query examples:
echo   docker exec llm-gateway-dev-clickhouse clickhouse-client --query "SELECT * FROM llm_gateway.llm_usage_logs FORMAT Pretty"
echo.
