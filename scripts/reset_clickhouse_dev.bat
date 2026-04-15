@echo off
REM ============================================================================
REM Reset ClickHouse Dev Environment (Windows)
REM ============================================================================
REM Purpose: Completely reset ClickHouse dev database (delete volume and restart)
REM WARNING: This will DELETE ALL DATA in ClickHouse dev database!
REM
REM Usage:
REM   scripts\reset_clickhouse_dev.bat
REM ============================================================================

echo ==========================================
echo ClickHouse Dev Environment Reset
echo ==========================================
echo.
echo WARNING: This will DELETE ALL ClickHouse data!
echo.
set /p confirm="Are you sure you want to continue? (yes/no): "

if not "%confirm%"=="yes" (
    echo Aborted.
    exit /b 0
)

echo.
echo Stopping ClickHouse container...
docker-compose -f docker-compose.dev.yml stop clickhouse clickhouse-analytics-worker

echo.
echo Removing ClickHouse container...
docker-compose -f docker-compose.dev.yml rm -f clickhouse clickhouse-analytics-worker

echo.
echo Removing ClickHouse volume...
docker volume rm llm-gateway_clickhouse_dev_data 2>nul

echo.
echo ClickHouse reset complete!
echo.
echo Next steps:
echo   1. Start ClickHouse: docker-compose -f docker-compose.dev.yml up -d clickhouse
echo   2. Wait 10 seconds for initialization
echo   3. Verify schema: scripts\verify_clickhouse_schema.bat
echo.
