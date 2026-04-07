@echo off
REM Integration Test Runner for Windows
REM 통합 테스트 실행 스크립트 (Windows)

setlocal

set MODE=%1
if "%MODE%"=="" set MODE=minimal

echo =========================================
echo LLM Gateway - Integration Test Runner
echo =========================================
echo.

if "%MODE%"=="minimal" goto minimal
if "%MODE%"=="full" goto full
if "%MODE%"=="quick" goto quick
if "%MODE%"=="cleanup" goto cleanup
goto usage

:minimal
echo [32mRunning MINIMAL integration tests (PostgreSQL + Redis only)[0m
echo Fast (~10 seconds)
echo.

echo Starting minimal services...
docker-compose -f docker-compose.test.yml up -d postgres-test redis-test

echo Waiting for services to be healthy...
timeout /t 10 /nobreak >nul

echo Running tests...
pytest tests\integration\test_database_integration.py -v --tb=short

echo Cleaning up...
docker-compose -f docker-compose.test.yml down -v

goto done

:full
echo [33mRunning FULL integration tests (All services)[0m
echo Slow (~60-90 seconds)
echo.

echo Starting all services (this may take 30-60 seconds)...
docker-compose -f docker-compose.test.yml --profile full up -d

echo Waiting for all services to be healthy...
timeout /t 60 /nobreak >nul

echo Running all integration tests...
pytest tests\integration\ -v --tb=short

echo Cleaning up...
docker-compose -f docker-compose.test.yml --profile full down -v

goto done

:quick
echo [32mRunning QUICK check (database tests only, no cleanup)[0m
echo Very fast (~5 seconds)
echo.

pytest tests\integration\test_database_integration.py::TestPostgreSQLIntegration::test_database_connection -v
pytest tests\integration\test_database_integration.py::TestRedisIntegration::test_redis_connection -v

goto done

:cleanup
echo Cleaning up test services...
docker-compose -f docker-compose.test.yml --profile full down -v
echo [32mCleanup complete[0m
goto end

:usage
echo [31mUnknown mode: %MODE%[0m
echo.
echo Usage: %0 [minimal^|full^|quick^|cleanup]
echo.
echo Modes:
echo   minimal  - Database + Redis only (fast, ~10s)
echo   full     - All services (slow, ~60-90s)
echo   quick    - Quick connectivity check (very fast, ~5s)
echo   cleanup  - Stop and remove all test services
exit /b 1

:done
echo.
echo [32mDone![0m

:end
endlocal
