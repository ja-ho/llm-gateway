@echo off
REM LLM Gateway 시작 스크립트

echo ============================================================
echo LLM Gateway Startup Script
echo ============================================================
echo.

REM 가상환경 활성화 확인
if not exist "venv\Scripts\activate.bat" (
    echo [ERROR] 가상환경이 없습니다!
    echo 먼저 setup.bat을 실행하세요.
    pause
    exit /b 1
)

echo [1/4] 가상환경 활성화 중...
call venv\Scripts\activate.bat

echo [2/4] Docker 서비스 확인 중...
docker-compose ps postgres redis >nul 2>&1
if errorlevel 1 (
    echo [WARN] Docker 서비스가 실행되지 않았습니다.
    echo Docker를 시작하시겠습니까? (Y/N^)
    set /p start_docker=
    if /i "%start_docker%"=="Y" (
        echo Docker 서비스 시작 중...
        docker-compose up -d postgres redis
        timeout /t 5 /nobreak >nul
    ) else (
        echo [INFO] 로컬 PostgreSQL/Redis를 사용합니다.
    )
) else (
    echo ✓ Docker 서비스 실행 중
)

echo [3/4] .env 파일 확인 중...
if not exist ".env" (
    echo [ERROR] .env 파일이 없습니다!
    echo .env.example을 복사하여 .env를 생성하고 API 키를 설정하세요.
    pause
    exit /b 1
)
echo ✓ .env 파일 존재

echo [4/4] LiteLLM Proxy 시작 중...
echo.
echo ============================================================
echo LiteLLM Proxy가 http://localhost:4000 에서 시작됩니다.
echo 중지하려면 Ctrl+C를 누르세요.
echo ============================================================
echo.

litellm --config config.yaml --port 4000

REM 오류 발생 시
if errorlevel 1 (
    echo.
    echo [ERROR] LiteLLM 실행 중 오류가 발생했습니다.
    echo SETUP_GUIDE.md의 문제 해결 섹션을 참고하세요.
    pause
)
