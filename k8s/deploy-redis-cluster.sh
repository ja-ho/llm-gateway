#!/bin/bash
#
# Redis Cluster Deployment Script for Kubernetes
#
# Usage:
#   ./k8s/deploy-redis-cluster.sh [action]
#
# Actions:
#   deploy    - Deploy Redis Cluster (default)
#   init      - Initialize cluster (run after deploy)
#   status    - Show cluster status
#   scale     - Scale cluster replicas
#   test      - Test cluster connectivity
#   delete    - Delete Redis Cluster
#   recreate  - Delete and redeploy cluster

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ACTION="${1:-deploy}"
NAMESPACE="llm-gateway"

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

    if ! kubectl cluster-info &> /dev/null; then
        log_error "Cannot connect to Kubernetes cluster"
        exit 1
    fi

    log_info "Connected to cluster: $(kubectl config current-context)"
}

# Create namespace
create_namespace() {
    log_info "Creating namespace..."
    kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -
}

# Deploy Redis Cluster
deploy_cluster() {
    log_info "Deploying Redis Cluster..."

    create_namespace

    log_info "Applying Redis Cluster manifests..."
    kubectl apply -f "$SCRIPT_DIR/redis-cluster.yaml"

    log_info "Waiting for StatefulSet to be ready..."
    kubectl rollout status statefulset/redis-cluster -n "$NAMESPACE" --timeout=10m

    log_info "Redis Cluster deployed successfully!"
    show_status
}

# Initialize Redis Cluster
init_cluster() {
    log_info "Initializing Redis Cluster..."

    # Check if pods are ready
    READY_PODS=$(kubectl get pods -n "$NAMESPACE" -l app=redis-cluster --field-selector=status.phase=Running --no-headers 2>/dev/null | wc -l)
    if [ "$READY_PODS" -lt 6 ]; then
        log_error "Not all Redis pods are ready. Found $READY_PODS/6 pods."
        log_info "Waiting for pods to be ready..."
        kubectl wait --for=condition=Ready pod -l app=redis-cluster -n "$NAMESPACE" --timeout=5m
    fi

    # Delete old init job if exists
    kubectl delete job redis-cluster-init -n "$NAMESPACE" --ignore-not-found=true

    # Extract and apply only the Job manifest
    log_info "Creating cluster init job..."
    kubectl apply -f - <<EOF
apiVersion: batch/v1
kind: Job
metadata:
  name: redis-cluster-init
  namespace: $NAMESPACE
spec:
  ttlSecondsAfterFinished: 100
  template:
    spec:
      restartPolicy: OnFailure
      containers:
      - name: redis-cluster-init
        image: redis:7-alpine
        command:
        - /bin/sh
        - -c
        - |
          set -e
          echo "Waiting for Redis pods to be ready..."
          sleep 10

          # Build cluster node list
          CLUSTER_NODES=""
          for i in 0 1 2 3 4 5; do
            CLUSTER_NODES="\$CLUSTER_NODES redis-cluster-\$i.redis-cluster-headless.$NAMESPACE.svc.cluster.local:6379"
          done

          echo "Creating Redis Cluster with nodes: \$CLUSTER_NODES"

          # Create cluster (3 masters + 3 replicas)
          redis-cli --cluster create \$CLUSTER_NODES \\
            --cluster-replicas 1 \\
            --cluster-yes

          echo "Redis Cluster initialized successfully!"

          # Verify cluster
          redis-cli -h redis-cluster-0.redis-cluster-headless.$NAMESPACE.svc.cluster.local cluster info
          redis-cli -h redis-cluster-0.redis-cluster-headless.$NAMESPACE.svc.cluster.local cluster nodes
EOF

    log_info "Waiting for cluster initialization to complete..."
    kubectl wait --for=condition=complete job/redis-cluster-init -n "$NAMESPACE" --timeout=5m

    log_info "Cluster initialization completed!"

    # Show init logs
    log_info "Initialization logs:"
    kubectl logs -n "$NAMESPACE" job/redis-cluster-init

    # Show cluster info
    show_cluster_info
}

# Show cluster status
show_status() {
    log_info "Redis Cluster Status:"
    echo ""
    kubectl get statefulset redis-cluster -n "$NAMESPACE"
    echo ""
    kubectl get pods -n "$NAMESPACE" -l app=redis-cluster
    echo ""
    kubectl get svc -n "$NAMESPACE" -l app=redis-cluster
    echo ""
    kubectl get pvc -n "$NAMESPACE" | grep redis-cluster || echo "No PVCs found"
}

# Show cluster info
show_cluster_info() {
    log_info "Redis Cluster Info:"
    echo ""

    POD="redis-cluster-0"

    log_info "Cluster Info:"
    kubectl exec -it "$POD" -n "$NAMESPACE" -- redis-cli cluster info || true

    echo ""
    log_info "Cluster Nodes:"
    kubectl exec -it "$POD" -n "$NAMESPACE" -- redis-cli cluster nodes || true

    echo ""
    log_info "Cluster Slots:"
    kubectl exec -it "$POD" -n "$NAMESPACE" -- redis-cli cluster slots || true
}

# Test cluster connectivity
test_cluster() {
    log_info "Testing Redis Cluster connectivity..."

    POD="redis-cluster-0"

    log_info "Testing PING..."
    kubectl exec -it "$POD" -n "$NAMESPACE" -- redis-cli ping

    log_info "Testing SET/GET..."
    kubectl exec -it "$POD" -n "$NAMESPACE" -- redis-cli set test-key "Hello Redis Cluster"
    VALUE=$(kubectl exec -it "$POD" -n "$NAMESPACE" -- redis-cli get test-key)
    echo "Value: $VALUE"

    log_info "Testing cluster commands..."
    kubectl exec -it "$POD" -n "$NAMESPACE" -- redis-cli cluster info

    log_info "Cleanup test key..."
    kubectl exec -it "$POD" -n "$NAMESPACE" -- redis-cli del test-key

    log_info "All tests passed!"
}

# Scale cluster
scale_cluster() {
    REPLICAS="${2:-6}"
    log_info "Scaling Redis Cluster to $REPLICAS replicas..."

    kubectl scale statefulset redis-cluster -n "$NAMESPACE" --replicas="$REPLICAS"

    log_info "Waiting for scale to complete..."
    kubectl rollout status statefulset/redis-cluster -n "$NAMESPACE" --timeout=5m

    log_info "Scaled successfully!"
    show_status
}

# Delete cluster
delete_cluster() {
    log_warn "Deleting Redis Cluster..."
    read -p "Are you sure? This will delete all data! (yes/no): " -r
    echo
    if [[ ! $REPLY =~ ^yes$ ]]; then
        log_info "Deletion cancelled"
        exit 0
    fi

    log_info "Deleting Redis Cluster resources..."
    kubectl delete -f "$SCRIPT_DIR/redis-cluster.yaml" --ignore-not-found=true

    log_info "Waiting for pods to terminate..."
    kubectl wait --for=delete pod -l app=redis-cluster -n "$NAMESPACE" --timeout=2m || true

    log_info "Deleting PVCs..."
    kubectl delete pvc -n "$NAMESPACE" -l app=redis-cluster --ignore-not-found=true

    log_info "Redis Cluster deleted successfully!"
}

# Recreate cluster
recreate_cluster() {
    log_info "Recreating Redis Cluster..."
    delete_cluster
    sleep 5
    deploy_cluster
    sleep 10
    init_cluster
}

# Show logs
show_logs() {
    POD="${2:-redis-cluster-0}"
    log_info "Showing logs for $POD..."
    kubectl logs -n "$NAMESPACE" "$POD" -f
}

# Port forward for local access
port_forward() {
    POD="${2:-redis-cluster-0}"
    PORT="${3:-6379}"
    log_info "Port forwarding $POD:6379 to localhost:$PORT..."
    kubectl port-forward -n "$NAMESPACE" "$POD" "$PORT:6379"
}

# Main
main() {
    echo "=================================="
    echo "Redis Cluster Deployment"
    echo "=================================="
    echo ""

    check_prerequisites

    case "$ACTION" in
        deploy)
            deploy_cluster
            ;;
        init)
            init_cluster
            ;;
        status)
            show_status
            show_cluster_info
            ;;
        test)
            test_cluster
            ;;
        scale)
            scale_cluster "$@"
            ;;
        delete)
            delete_cluster
            ;;
        recreate)
            recreate_cluster
            ;;
        logs)
            show_logs "$@"
            ;;
        port-forward|pf)
            port_forward "$@"
            ;;
        *)
            log_error "Unknown action: $ACTION"
            echo ""
            echo "Usage: $0 [action]"
            echo ""
            echo "Actions:"
            echo "  deploy       - Deploy Redis Cluster"
            echo "  init         - Initialize cluster (after deploy)"
            echo "  status       - Show cluster status"
            echo "  test         - Test cluster connectivity"
            echo "  scale N      - Scale to N replicas"
            echo "  logs [pod]   - Show logs"
            echo "  port-forward - Port forward for local access"
            echo "  delete       - Delete Redis Cluster"
            echo "  recreate     - Delete and redeploy"
            echo ""
            exit 1
            ;;
    esac
}

main "$@"
