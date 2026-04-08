#!/bin/bash
#
# Kubernetes Worker Deployment Script
#
# Usage:
#   ./k8s/deploy.sh [environment] [action]
#
# Examples:
#   ./k8s/deploy.sh dev apply
#   ./k8s/deploy.sh prod delete
#   ./k8s/deploy.sh staging status

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENVIRONMENT="${1:-dev}"
ACTION="${2:-apply}"

# Colors
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

log_info() { echo -e "${GREEN}[INFO]${NC} $1"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error() { echo -e "${RED}[ERROR]${NC} $1"; }

# Check prerequisites
check_prerequisites() {
    log_info "Checking prerequisites..."

    if ! command -v kubectl &> /dev/null; then
        log_error "kubectl is not installed"
        exit 1
    fi

    # Check cluster connection
    if ! kubectl cluster-info &> /dev/null; then
        log_error "Cannot connect to Kubernetes cluster"
        exit 1
    fi

    log_info "Connected to cluster: $(kubectl config current-context)"
}

# Apply worker deployments
apply_workers() {
    log_info "Deploying workers to Kubernetes..."

    # Create namespace
    kubectl create namespace llm-gateway --dry-run=client -o yaml | kubectl apply -f -

    # Apply secrets (if exists)
    if [ -f "$SCRIPT_DIR/workers-secrets.yaml" ]; then
        log_info "Applying secrets..."
        kubectl apply -f "$SCRIPT_DIR/workers-secrets.yaml"
    else
        log_warn "Secrets file not found. Please create workers-secrets.yaml from template."
    fi

    # Apply worker deployments
    log_info "Applying worker deployments..."
    kubectl apply -f "$SCRIPT_DIR/workers-deployment.yaml"

    log_info "Waiting for rollout to complete..."
    kubectl rollout status deployment/postgres-billing-worker -n llm-gateway --timeout=5m
    kubectl rollout status deployment/clickhouse-analytics-worker -n llm-gateway --timeout=5m

    log_info "Workers deployed successfully"
    show_status
}

# Delete worker deployments
delete_workers() {
    log_warn "Deleting workers from Kubernetes..."
    kubectl delete -f "$SCRIPT_DIR/workers-deployment.yaml" --ignore-not-found=true
    log_info "Workers deleted"
}

# Show worker status
show_status() {
    log_info "Worker Status:"
    echo ""
    kubectl get deployments -n llm-gateway -l component=worker
    echo ""
    kubectl get pods -n llm-gateway -l component=worker
    echo ""
    kubectl get hpa -n llm-gateway
}

# Show worker logs
show_logs() {
    local WORKER="${3:-postgres-billing-worker}"
    log_info "Showing logs for $WORKER..."

    POD=$(kubectl get pods -n llm-gateway -l app="$WORKER" -o jsonpath='{.items[0].metadata.name}')

    if [ -z "$POD" ]; then
        log_error "No pods found for $WORKER"
        exit 1
    fi

    kubectl logs -n llm-gateway "$POD" -f
}

# Scale workers
scale_workers() {
    local WORKER="${3:-postgres-billing-worker}"
    local REPLICAS="${4:-2}"

    log_info "Scaling $WORKER to $REPLICAS replicas..."
    kubectl scale deployment/"$WORKER" -n llm-gateway --replicas="$REPLICAS"
    log_info "Scaled successfully"
}

# Main
main() {
    echo "=================================="
    echo "Kubernetes Worker Deployment"
    echo "=================================="
    echo ""

    check_prerequisites

    case "$ACTION" in
        apply|deploy)
            apply_workers
            ;;
        delete|remove)
            delete_workers
            ;;
        status)
            show_status
            ;;
        logs)
            show_logs "$@"
            ;;
        scale)
            scale_workers "$@"
            ;;
        *)
            log_error "Unknown action: $ACTION"
            echo ""
            echo "Usage: $0 [environment] [action]"
            echo ""
            echo "Actions:"
            echo "  apply      - Deploy workers"
            echo "  delete     - Remove workers"
            echo "  status     - Show worker status"
            echo "  logs       - Show worker logs"
            echo "  scale      - Scale workers"
            echo ""
            exit 1
            ;;
    esac
}

main "$@"
