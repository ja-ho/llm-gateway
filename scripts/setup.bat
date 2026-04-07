@echo off
REM LLM Gateway 초기 설정 스크립트

echo ============================================================
echo LLM Gateway Setup Script
echo ============================================================
echo.

REM Python 확인
echo [1/7] Python 설치 확인...
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python이 설치되지 않았습니다!
    echo https://www.python.org/downloads/ 에서 Python 3.9 이상을 설치하세요.
    pause
    exit /b 1
)
for /f "tokens=2" %%i in ('python --version 2^>^&1') do set PYTHON_VERSION=%%i
echo ✓ Python %PYTHON_VERSION% 설치됨

REM 가상환경 생성
echo [2/7] 가상환경 생성...
if exist "venv" (
    echo ✓ 가상환경이 이미 존재합니다.
) else (
    python -m venv venv
    echo ✓ 가상환경 생성 완료
)

REM 가상환경 활성화
echo [3/7] 가상환경 활성화...
call venv\Scripts\activate.bat

REM 패키지 설치
echo [4/7] Python 패키지 설치 중... (시간이 걸릴 수 있습니다)
echo.
echo 설치 중인 주요 패키지:
echo   - LiteLLM Proxy Server (핵심 게이트웨이)
echo   - PostgreSQL 드라이버 (asyncpg)
echo   - Redis 클라이언트 (redis)
echo   - FastAPI, Uvicorn (웹 서버)
echo.
pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] 패키지 설치 실패!
    pause
    exit /b 1
)
echo.
echo ✓ 패키지 설치 완료
echo.
echo LiteLLM 버전 확인:
litellm --version 2>nul
if errorlevel 1 (
    echo [WARN] LiteLLM 명령어를 찾을 수 없습니다. 가상환경을 다시 활성화하세요.
) else (
    echo ✓ LiteLLM 정상 설치됨
)
echo.

REM .env 파일 생성
echo [5/7] 환경 변수 파일 생성...
if exist ".env" (
    echo ✓ .env 파일이 이미 존재합니다.
) else (
    copy .env.example .env
    echo ✓ .env 파일 생성 완료
    echo.
    echo [중요] .env 파일을 열어서 다음 항목을 설정하세요:
    echo   - ANTHROPIC_API_KEY=여기에입력
    echo   - POSTGRES_PASSWORD=원하는비밀번호
    echo.
)

REM Docker 확인
echo [6/7] Docker 설치 확인...
docker --version >nul 2>&1
if errorlevel 1 (
    echo [WARN] Docker가 설치되지 않았습니다.
    echo Docker Desktop을 설치하거나, PostgreSQL과 Redis를 수동으로 설치하세요.
    echo 자세한 내용은 SETUP_GUIDE.md를 참고하세요.
    set USE_DOCKER=N
) else (
    echo ✓ Docker 설치됨
    set USE_DOCKER=Y
)

REM Docker 서비스 시작
if "%USE_DOCKER%"=="Y" (
    echo [7/7] Docker 서비스 시작...
    docker-compose up -d postgres redis
    if errorlevel 1 (
        echo [ERROR] Docker 서비스 시작 실패!
        echo Docker Desktop이 실행 중인지 확인하세요.
        pause
        exit /b 1
    )

    echo ✓ PostgreSQL과 Redis 시작됨
    echo.
    echo 데이터베이스 초기화를 기다리는 중... (10초)
    timeout /t 10 /nobreak >nul

    echo.
    echo 데이터베이스 초기화 확인...
    docker exec llm-gateway-postgres psql -U postgres -d llm_gateway -c "\dt" >nul 2>&1
    if errorlevel 1 (
        echo [WARN] 데이터베이스 초기화가 완료되지 않았을 수 있습니다.
        echo 몇 초 후 다시 시도하세요.
    ) else (
        echo ✓ 데이터베이스 초기화 완료
    )
) else (
    echo [7/7] PostgreSQL과 Redis를 수동으로 설정하세요.
    echo SETUP_GUIDE.md의 "방법 B: 로컬 설치로 실행" 섹션을 참고하세요.
)

echo.
echo ============================================================
echo 설정 완료!
echo ============================================================
echo.
echo 다음 단계:
echo 1. .env 파일을 열어서 API 키를 설정하세요
echo    notepad .env
echo.
echo 2. LiteLLM Proxy를 시작하세요:
echo    start.bat
echo.
echo 3. 새 터미널에서 테스트를 실행하세요:
echo    venv\Scripts\activate
echo    python test_gateway.py test-api-key-12345
echo.
echo 자세한 가이드: SETUP_GUIDE.md
echo ============================================================
pause
