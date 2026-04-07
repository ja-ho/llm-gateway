#!/bin/bash

# Integration Test Runner
# 통합 테스트 실행 스크립트

set -e

echo "========================================="
echo "LLM Gateway - Integration Test Runner"
echo "========================================="
echo ""

# Colors
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

# Test modes
MODE=${1:-minimal}

case $MODE in
  minimal)
    echo -e "${GREEN}Running MINIMAL integration tests (PostgreSQL + Redis only)${NC}"
    echo "⚡ Fast (~10 seconds)"
    echo ""

    # Start minimal services
    echo "📦 Starting minimal services..."
    docker-compose -f docker-compose.test.yml up -d postgres-test redis-test

    # Wait for services
    echo "⏳ Waiting for services to be healthy..."
    sleep 10

    # Run tests
    echo "🧪 Running tests..."
    pytest tests/integration/test_database_integration.py -v --tb=short

    # Cleanup
    echo "🧹 Cleaning up..."
    docker-compose -f docker-compose.test.yml down -v
    ;;

  full)
    echo -e "${YELLOW}Running FULL integration tests (All services)${NC}"
    echo "🐌 Slow (~60-90 seconds)"
    echo ""

    # Start all services
    echo "📦 Starting all services (this may take 30-60 seconds)..."
    docker-compose -f docker-compose.test.yml --profile full up -d

    # Wait for services
    echo "⏳ Waiting for all services to be healthy..."
    sleep 60

    # Run all tests
    echo "🧪 Running all integration tests..."
    pytest tests/integration/ -v --tb=short

    # Cleanup
    echo "🧹 Cleaning up..."
    docker-compose -f docker-compose.test.yml --profile full down -v
    ;;

  quick)
    echo -e "${GREEN}Running QUICK check (database tests only, no cleanup)${NC}"
    echo "⚡ Very fast (~5 seconds)"
    echo ""

    # Assume services are already running
    pytest tests/integration/test_database_integration.py::TestPostgreSQLIntegration::test_database_connection -v
    pytest tests/integration/test_database_integration.py::TestRedisIntegration::test_redis_connection -v
    ;;

  cleanup)
    echo "🧹 Cleaning up test services..."
    docker-compose -f docker-compose.test.yml --profile full down -v
    echo -e "${GREEN}✅ Cleanup complete${NC}"
    ;;

  *)
    echo -e "${RED}❌ Unknown mode: $MODE${NC}"
    echo ""
    echo "Usage: $0 [minimal|full|quick|cleanup]"
    echo ""
    echo "Modes:"
    echo "  minimal  - Database + Redis only (fast, ~10s)"
    echo "  full     - All services (slow, ~60-90s)"
    echo "  quick    - Quick connectivity check (very fast, ~5s)"
    echo "  cleanup  - Stop and remove all test services"
    exit 1
    ;;
esac

echo ""
echo -e "${GREEN}✅ Done!${NC}"
