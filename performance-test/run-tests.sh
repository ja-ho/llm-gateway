#!/bin/bash

# Performance Test Runner Script
# Run k6 performance tests against LLM Gateway

set -e

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Default values
BASE_URL="${BASE_URL:-http://localhost:4000}"
AUTH_URL="${AUTH_URL:-http://localhost:8000}"
OUTPUT_DIR="./results/$(date +%Y%m%d_%H%M%S)"

# Functions
print_header() {
    echo -e "${GREEN}================================${NC}"
    echo -e "${GREEN}$1${NC}"
    echo -e "${GREEN}================================${NC}"
}

print_info() {
    echo -e "${YELLOW}ℹ️  $1${NC}"
}

print_error() {
    echo -e "${RED}❌ $1${NC}"
}

print_success() {
    echo -e "${GREEN}✅ $1${NC}"
}

check_k6() {
    if ! command -v k6 &> /dev/null; then
        print_error "k6 is not installed"
        echo ""
        echo "Install k6:"
        echo "  macOS:   brew install k6"
        echo "  Linux:   sudo apt install k6"
        echo "  Windows: choco install k6"
        echo "  Or:      https://k6.io/docs/getting-started/installation/"
        exit 1
    fi

    print_success "k6 found: $(k6 version)"
}

check_services() {
    print_info "Checking if services are running..."

    # Check Auth Service
    if ! curl -sf "${AUTH_URL}/health" > /dev/null 2>&1; then
        print_error "Auth Service not reachable at ${AUTH_URL}"
        echo "Start services: docker-compose up -d"
        exit 1
    fi

    # Check LiteLLM
    if ! curl -sf "${BASE_URL}/health/liveliness" > /dev/null 2>&1; then
        print_error "LiteLLM not reachable at ${BASE_URL}"
        echo "Start services: docker-compose up -d"
        exit 1
    fi

    print_success "Services are running"
}

run_test() {
    local test_name=$1
    local test_file="k6/${test_name}.js"

    if [ ! -f "$test_file" ]; then
        print_error "Test file not found: $test_file"
        exit 1
    fi

    print_header "Running ${test_name}"

    mkdir -p "$OUTPUT_DIR"

    k6 run \
        --out json="${OUTPUT_DIR}/${test_name}.json" \
        -e BASE_URL="${BASE_URL}" \
        -e AUTH_URL="${AUTH_URL}" \
        "$test_file"

    local exit_code=$?

    if [ $exit_code -eq 0 ]; then
        print_success "${test_name} completed successfully"
    else
        print_error "${test_name} failed with exit code $exit_code"
    fi

    return $exit_code
}

# Usage
usage() {
    cat << EOF
Usage: $0 [TEST_TYPE]

Test Types:
    smoke       Quick sanity check (1 minute, ~2 TPS)
    scenario    Operational peak load (10 minutes, 350 TPS) ⭐
    stress      Extreme system limit (15 minutes, 800 TPS) - All users burst
    soak        24-hour stability test (350 TPS at peak)
    all         Run all operational tests (smoke + scenario)

Environment Variables:
    BASE_URL    LiteLLM endpoint (default: http://localhost:4000)
    AUTH_URL    Auth Service endpoint (default: http://localhost:8000)

Examples:
    $0 smoke
    $0 scenario
    BASE_URL=http://prod:4000 AUTH_URL=http://prod:8000 $0 stress
EOF
    exit 1
}

# Main
main() {
    local test_type="${1:-}"

    if [ -z "$test_type" ]; then
        usage
    fi

    print_header "k6 Performance Test Suite"
    echo "Target:     ${BASE_URL}"
    echo "Auth:       ${AUTH_URL}"
    echo "Output:     ${OUTPUT_DIR}"
    echo ""

    check_k6
    check_services

    case "$test_type" in
        smoke)
            run_test "smoke-test"
            ;;
        scenario)
            run_test "scenario-test"
            ;;
        stress)
            print_info "Stress test will push system to extreme limits (800 TPS - all users burst)"
            read -p "Continue? (y/N): " confirm
            if [[ $confirm =~ ^[Yy]$ ]]; then
                run_test "stress-test"
            else
                print_info "Cancelled"
                exit 0
            fi
            ;;
        soak)
            print_info "Soak test will run for 24 hours at peak load (350 TPS)"
            read -p "Continue? (y/N): " confirm
            if [[ $confirm =~ ^[Yy]$ ]]; then
                run_test "soak-test"
            else
                print_info "Cancelled"
                exit 0
            fi
            ;;
        all)
            print_info "Running all operational tests (smoke + scenario)"
            run_test "smoke-test"
            run_test "scenario-test"
            print_success "All operational tests completed"
            ;;
        extreme)
            print_info "Running extreme tests (stress + soak)"
            run_test "stress-test"
            read -p "Continue with 24h soak test? (y/N): " confirm
            if [[ $confirm =~ ^[Yy]$ ]]; then
                run_test "soak-test"
            fi
            ;;
        *)
            print_error "Unknown test type: $test_type"
            usage
            ;;
    esac

    print_success "Results saved to: ${OUTPUT_DIR}"
}

main "$@"
