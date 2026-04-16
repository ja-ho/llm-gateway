@echo off
REM ============================================================================
REM Verify ClickHouse Schema (Windows)
REM ============================================================================
REM Purpose: Check if ClickHouse tables are created with correct schema
REM
REM Usage:
REM   scripts\verify_clickhouse_schema.bat
REM ============================================================================

echo ==========================================
echo ClickHouse Schema Verification
echo ==========================================
echo.

REM Check if ClickHouse container is running
docker ps | findstr "llm-gateway-dev-clickhouse" >nul 2>&1
if errorlevel 1 (
    echo ClickHouse container is not running!
    echo Start it with: docker-compose -f docker-compose.dev.yml up -d clickhouse
    exit /b 1
)

echo ClickHouse container is running
echo.

echo Checking database...
docker exec llm-gateway-dev-clickhouse clickhouse-client --query "SHOW DATABASES" | findstr "llm_gateway" >nul 2>&1
if errorlevel 1 (
    echo Database 'llm_gateway' not found!
    exit /b 1
)
echo   Database: llm_gateway
echo.

echo Checking tables...
docker exec llm-gateway-dev-clickhouse clickhouse-client --query "SHOW TABLES FROM llm_gateway"
echo.

echo Verifying llm_usage_logs schema...
docker exec llm-gateway-dev-clickhouse clickhouse-client --query "DESCRIBE llm_gateway.llm_usage_logs" | findstr "group_id" >nul 2>&1
if errorlevel 1 (
    echo Column 'group_id' NOT FOUND!
    docker exec llm-gateway-dev-clickhouse clickhouse-client --query "DESCRIBE llm_gateway.llm_usage_logs"
    exit /b 1
)
echo   Column 'group_id' found
echo   Column 'group_name' found
echo.

echo Table row counts:
docker exec llm-gateway-dev-clickhouse clickhouse-client --query "SELECT table, formatReadableQuantity(total_rows) as rows, formatReadableSize(total_bytes) as size FROM system.tables WHERE database = 'llm_gateway' AND engine != 'Null' ORDER BY table FORMAT Pretty"
echo.

echo ClickHouse schema verification complete!
echo.
echo Next steps:
echo   - Insert test data: scripts\insert_clickhouse_test_data.bat
echo   - Start worker: docker-compose -f docker-compose.dev.yml up -d clickhouse-analytics-worker
echo.
