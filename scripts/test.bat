@echo off
REM LLM Gateway 테스트 스크립트

echo ============================================================
echo LLM Gateway Test Script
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

REM API 키 입력 (기본값: test-api-key-12345)
set API_KEY=test-api-key-12345

if not "%~1"=="" (
    set API_KEY=%~1
)

echo API Key: %API_KEY%
echo.
echo 테스트 시작...
echo.

python test_gateway.py %API_KEY%

echo.
echo ============================================================
echo 테스트 완료
echo ============================================================
echo.
echo 사용량 확인:
echo   1. Redis: docker exec -it llm-gateway-redis redis-cli
echo   2. PostgreSQL: docker exec -it llm-gateway-postgres psql -U postgres -d llm_gateway
echo.
echo 자세한 내용은 SETUP_GUIDE.md를 참고하세요.
echo.
pause
