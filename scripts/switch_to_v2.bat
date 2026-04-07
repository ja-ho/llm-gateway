@echo off
REM V2로 전환하는 스크립트

echo ============================================================
echo Switching to V2 (Enterprise Architecture)
echo ============================================================
echo.

REM 백업 확인
if exist custom_callback.py (
    echo [1/6] Backing up V1 files...
    copy custom_callback.py custom_callback_v1.py.bak >nul 2>&1
    copy redis_manager.py redis_manager_v1.py.bak >nul 2>&1
    copy database.py database_v1.py.bak >nul 2>&1
    echo   - V1 files backed up
) else (
    echo [1/6] No existing files to backup
)

REM V2 파일 복사
echo [2/6] Copying V2 files...
if exist custom_callback_v2.py (
    copy custom_callback_v2.py custom_callback.py >nul 2>&1
    echo   - custom_callback.py
) else (
    echo   [ERROR] custom_callback_v2.py not found!
    pause
    exit /b 1
)

if exist redis_manager_v2.py (
    copy redis_manager_v2.py redis_manager.py >nul 2>&1
    echo   - redis_manager.py
) else (
    echo   [ERROR] redis_manager_v2.py not found!
    pause
    exit /b 1
)

if exist database_v2.py (
    copy database_v2.py database.py >nul 2>&1
    echo   - database.py
) else (
    echo   [ERROR] database_v2.py not found!
    pause
    exit /b 1
)

REM Docker 서비스 확인
echo [3/6] Checking Docker services...
docker-compose ps postgres redis >nul 2>&1
if errorlevel 1 (
    echo   [WARN] Docker services not running
    echo   Starting PostgreSQL and Redis...
    docker-compose up -d postgres redis
    timeout /t 5 /nobreak >nul
) else (
    echo   - PostgreSQL and Redis running
)

REM 테스트 사용자 확인
echo [4/6] Checking test user...
echo   Run this command to create test user:
echo   python hash_api_key.py test-v2-key-12345
echo   Then insert into DB with the generated hash
echo.

REM 정책 확인
echo [5/6] Database policy check...
echo   Run this SQL to set test limits:
echo   UPDATE usage_policies SET daily_token_limit = 500 WHERE id = 1;
echo.

echo [6/6] V2 switch complete!
echo.
echo ============================================================
echo Next Steps:
echo ============================================================
echo.
echo 1. Start LiteLLM Proxy:
echo    start.bat
echo.
echo 2. Run tests (in new terminal):
echo    python test_v2_local.py test-v2-key-12345
echo.
echo 3. Check documentation:
echo    V2_LOCAL_TEST.md
echo    ENTERPRISE_ARCHITECTURE.md
echo.
echo ============================================================
pause
