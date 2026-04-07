@echo off
REM LLM Gateway 중지 스크립트

echo ============================================================
echo LLM Gateway Stop Script
echo ============================================================
echo.

echo Docker 서비스 중지 중...
docker-compose stop

echo.
echo ✓ PostgreSQL과 Redis가 중지되었습니다.
echo.
echo 완전히 제거하려면 다음 명령을 실행하세요:
echo   docker-compose down
echo.
echo 데이터를 유지하면서 재시작하려면:
echo   docker-compose up -d
echo   start.bat
echo.
pause
