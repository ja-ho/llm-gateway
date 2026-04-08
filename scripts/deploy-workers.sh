#!/bin/bash
#
# Worker Deployment Script
# Deploys Kafka workers (PostgreSQL billing + ClickHouse analytics)
#
# Usage:
#   ./scripts/deploy-workers.sh [environment] [action]
#
# Arguments:
#   environment: dev|staging|prod (default: dev)
#   action: start|stop|restart|logs|status (default: start)
#
# Examples:
#   ./scripts/deploy-workers.sh dev start
#   ./scripts/deploy-workers.sh prod restart
#   ./scripts/deploy-workers.sh staging logs

set -e

# Configuration
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_ROOT"

# Default values
ENVIRONMENT="${1:-dev}"
ACTION="${2:-start}"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Logging functions
log_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Environment configuration
configure_environment() {
    case "$ENVIRONMENT" in
        dev|development)
            ENV_FILE=".env.dev"
            COMPOSE_FILE="docker-compose.yml"
            COMPOSE_PROJECT="llm-gateway-dev"
            ;;
        staging)
            ENV_FILE=".env.staging"
            COMPOSE_FILE="docker-compose.yml"
            COMPOSE_PROJECT="llm-gateway-staging"
            ;;
        prod|production)
            ENV_FILE=".env.prod"
            COMPOSE_FILE="docker-compose.yml"
            COMPOSE_PROJECT="llm-gateway-prod"
            ;;
        *)
            log_error "Unknown environment: $ENVIRONMENT"
            log_info "Valid environments: dev, staging, prod"
            exit 1
            ;;
    esac

    log_info "Environment: $ENVIRONMENT"
    log_info "Project: $COMPOSE_PROJECT"

    # Load environment variables
    if [ -f "$ENV_FILE" ]; then
        log_info "Loading environment from $ENV_FILE"
        export $(grep -v '^#' "$ENV_FILE" | xargs)
    else
        log_warn "Environment file $ENV_FILE not found, using defaults"
    fi
}

# Check prerequisites
check_prerequisites() {
    log_info "Checking prerequisites..."

    # Check Docker
    if ! command -v docker &> /dev/null; then
        log_error "Docker is not installed"
        exit 1
    fi

    # Check Docker Compose
    if ! command -v docker-compose &> /dev/null; then
        log_error "Docker Compose is not installed"
        exit 1
    fi

    # Check if Kafka is running
    if ! docker ps | grep -q "kafka"; then
        log_warn "Kafka container not running. Workers require Kafka to be running."
    fi

    # Check if PostgreSQL is running
    if ! docker ps | grep -q "postgres"; then
        log_warn "PostgreSQL container not running. Billing worker requires PostgreSQL."
    fi

    # Check if ClickHouse is running
    if ! docker ps | grep -q "clickhouse"; then
        log_warn "ClickHouse container not running. Analytics worker requires ClickHouse."
    fi

    log_info "Prerequisites check complete"
}

# Start workers
start_workers() {
    log_info "Starting workers..."

    # Build worker images
    log_info "Building worker images..."
    docker-compose -p "$COMPOSE_PROJECT" -f "$COMPOSE_FILE" build \
        postgres-billing-worker \
        clickhouse-analytics-worker

    # Start worker containers
    log_info "Starting worker containers..."
    docker-compose -p "$COMPOSE_PROJECT" -f "$COMPOSE_FILE" up -d \
        postgres-billing-worker \
        clickhouse-analytics-worker

    # Wait for workers to be healthy
    log_info "Waiting for workers to start..."
    sleep 5

    # Show status
    show_status
}

# Stop workers
stop_workers() {
    log_info "Stopping workers..."

    docker-compose -p "$COMPOSE_PROJECT" -f "$COMPOSE_FILE" stop \
        postgres-billing-worker \
        clickhouse-analytics-worker

    log_info "Workers stopped"
}

# Restart workers
restart_workers() {
    log_info "Restarting workers..."
    stop_workers
    sleep 2
    start_workers
}

# Show worker logs
show_logs() {
    log_info "Showing worker logs..."
    log_info "Press Ctrl+C to exit"

    docker-compose -p "$COMPOSE_PROJECT" -f "$COMPOSE_FILE" logs -f \
        postgres-billing-worker \
        clickhouse-analytics-worker
}

# Show worker status
show_status() {
    log_info "Worker Status:"
    echo ""

    # PostgreSQL Billing Worker
    if docker ps --format '{{.Names}}' | grep -q "postgres-billing-worker"; then
        echo -e "${GREEN}✓${NC} PostgreSQL Billing Worker: Running"
        POSTGRES_WORKER_ID=$(docker ps -q -f name=postgres-billing-worker)
        echo "  Container ID: $POSTGRES_WORKER_ID"
        echo "  Status: $(docker inspect -f '{{.State.Status}}' $POSTGRES_WORKER_ID)"
        echo "  Started: $(docker inspect -f '{{.State.StartedAt}}' $POSTGRES_WORKER_ID)"
    else
        echo -e "${RED}✗${NC} PostgreSQL Billing Worker: Not Running"
    fi

    echo ""

    # ClickHouse Analytics Worker
    if docker ps --format '{{.Names}}' | grep -q "clickhouse-analytics-worker"; then
        echo -e "${GREEN}✓${NC} ClickHouse Analytics Worker: Running"
        CLICKHOUSE_WORKER_ID=$(docker ps -q -f name=clickhouse-analytics-worker)
        echo "  Container ID: $CLICKHOUSE_WORKER_ID"
        echo "  Status: $(docker inspect -f '{{.State.Status}}' $CLICKHOUSE_WORKER_ID)"
        echo "  Started: $(docker inspect -f '{{.State.StartedAt}}' $CLICKHOUSE_WORKER_ID)"
    else
        echo -e "${RED}✗${NC} ClickHouse Analytics Worker: Not Running"
    fi

    echo ""
    log_info "To view logs: ./scripts/deploy-workers.sh $ENVIRONMENT logs"
}

# Check worker health
check_health() {
    log_info "Checking worker health..."

    # Check PostgreSQL worker
    if docker ps --format '{{.Names}}' | grep -q "postgres-billing-worker"; then
        POSTGRES_LOGS=$(docker logs --tail 20 llm-gateway-postgres-billing-worker 2>&1)
        if echo "$POSTGRES_LOGS" | grep -q "ERROR"; then
            log_error "PostgreSQL worker has errors in logs"
            echo "$POSTGRES_LOGS" | grep "ERROR"
        else
            log_info "PostgreSQL worker: Healthy"
        fi
    fi

    # Check ClickHouse worker
    if docker ps --format '{{.Names}}' | grep -q "clickhouse-analytics-worker"; then
        CLICKHOUSE_LOGS=$(docker logs --tail 20 llm-gateway-clickhouse-analytics-worker 2>&1)
        if echo "$CLICKHOUSE_LOGS" | grep -q "ERROR"; then
            log_error "ClickHouse worker has errors in logs"
            echo "$CLICKHOUSE_LOGS" | grep "ERROR"
        else
            log_info "ClickHouse worker: Healthy"
        fi
    fi
}

# Scale workers
scale_workers() {
    local REPLICAS="${3:-1}"
    log_info "Scaling workers to $REPLICAS replicas..."

    docker-compose -p "$COMPOSE_PROJECT" -f "$COMPOSE_FILE" up -d \
        --scale postgres-billing-worker="$REPLICAS" \
        --scale clickhouse-analytics-worker="$REPLICAS"

    log_info "Workers scaled to $REPLICAS replicas"
    show_status
}

# Main execution
main() {
    echo "=================================="
    echo "LLM Gateway Worker Deployment"
    echo "=================================="
    echo ""

    configure_environment
    check_prerequisites

    case "$ACTION" in
        start)
            start_workers
            ;;
        stop)
            stop_workers
            ;;
        restart)
            restart_workers
            ;;
        logs)
            show_logs
            ;;
        status)
            show_status
            ;;
        health)
            check_health
            ;;
        scale)
            scale_workers "$@"
            ;;
        *)
            log_error "Unknown action: $ACTION"
            echo ""
            echo "Usage: $0 [environment] [action]"
            echo ""
            echo "Environments:"
            echo "  dev        - Development environment"
            echo "  staging    - Staging environment"
            echo "  prod       - Production environment"
            echo ""
            echo "Actions:"
            echo "  start      - Start workers"
            echo "  stop       - Stop workers"
            echo "  restart    - Restart workers"
            echo "  logs       - Show worker logs"
            echo "  status     - Show worker status"
            echo "  health     - Check worker health"
            echo "  scale N    - Scale workers to N replicas"
            echo ""
            exit 1
            ;;
    esac
}

main "$@"
