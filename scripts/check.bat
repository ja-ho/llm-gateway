@echo off
REM LLM Gateway 상태 확인 스크립트

echo ============================================================
echo LLM Gateway Health Check
echo ============================================================
echo.

REM Docker 서비스 확인
echo [1] Docker 서비스 상태
echo ------------------------------------------------------------
docker-compose ps
echo.

REM PostgreSQL 연결 확인
echo [2] PostgreSQL 연결 테스트
echo ------------------------------------------------------------
docker exec llm-gateway-postgres pg_isready -U postgres
if errorlevel 1 (
    echo [ERROR] PostgreSQL이 응답하지 않습니다.
) else (
    echo ✓ PostgreSQL 정상
)
echo.

REM Redis 연결 확인
echo [3] Redis 연결 테스트
echo ------------------------------------------------------------
docker exec llm-gateway-redis redis-cli ping
if errorlevel 1 (
    echo [ERROR] Redis가 응답하지 않습니다.
) else (
    echo ✓ Redis 정상
)
echo.

REM LiteLLM 프록시 확인
echo [4] LiteLLM Proxy 상태
echo ------------------------------------------------------------
curl -s http://localhost:4000/health >nul 2>&1
if errorlevel 1 (
    echo [ERROR] LiteLLM Proxy가 응답하지 않습니다.
    echo start.bat을 실행하여 프록시를 시작하세요.
) else (
    echo ✓ LiteLLM Proxy 정상 (http://localhost:4000)
)
echo.

REM 환경 변수 확인
echo [5] 환경 변수 파일
echo ------------------------------------------------------------
if exist ".env" (
    echo ✓ .env 파일 존재
) else (
    echo [ERROR] .env 파일이 없습니다!
    echo .env.example을 복사하여 .env를 생성하세요.
)
echo.

REM Python 패키지 확인
echo [6] Python 패키지
echo ------------------------------------------------------------
if exist "venv\Scripts\activate.bat" (
    call venv\Scripts\activate.bat
    pip show litellm | findstr "Version"
    echo.
) else (
    echo [ERROR] 가상환경이 없습니다.
    echo setup.bat을 실행하세요.
)
echo.

REM 데이터베이스 테이블 확인
echo [7] 데이터베이스 테이블
echo ------------------------------------------------------------
docker exec llm-gateway-postgres psql -U postgres -d llm_gateway -c "\dt" 2>nul
if errorlevel 1 (
    echo [ERROR] 데이터베이스 테이블을 확인할 수 없습니다.
) else (
    echo ✓ 데이터베이스 테이블 확인 완료
)
echo.

REM 요약
echo ============================================================
echo 상태 요약
echo ============================================================
echo.
echo 모든 구성 요소가 정상이면 test.bat을 실행하여 테스트하세요.
echo 문제가 있다면 SETUP_GUIDE.md의 문제 해결 섹션을 참고하세요.
echo.
pause
