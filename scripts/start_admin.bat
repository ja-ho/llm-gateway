@echo off
REM Admin API 시작 스크립트

echo ============================================================
echo LLM Gateway Admin API Startup
echo ============================================================
echo.

REM 가상환경 활성화
if not exist "venv\Scripts\activate.bat" (
    echo [ERROR] 가상환경이 없습니다!
    echo 먼저 setup.bat을 실행하세요.
    pause
    exit /b 1
)

call venv\Scripts\activate.bat

echo Admin API를 http://localhost:8000 에서 시작합니다.
echo.
echo 사용 가능한 엔드포인트:
echo   - http://localhost:8000/docs (Swagger UI)
echo   - http://localhost:8000/stats/cache
echo   - http://localhost:8000/stats/batch_logger
echo   - http://localhost:8000/health
echo.
echo 중지하려면 Ctrl+C를 누르세요.
echo ============================================================
echo.

uvicorn admin_api:app --port 8000 --reload

if errorlevel 1 (
    echo.
    echo [ERROR] Admin API 실행 중 오류가 발생했습니다.
    pause
)
