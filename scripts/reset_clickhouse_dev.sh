#!/bin/bash
# ============================================================================
# Reset ClickHouse Dev Environment
# ============================================================================
# Purpose: Completely reset ClickHouse dev database (delete volume and restart)
# WARNING: This will DELETE ALL DATA in ClickHouse dev database!
#
# Usage:
#   ./scripts/reset_clickhouse_dev.sh
# ============================================================================

set -e  # Exit on error

echo "=========================================="
echo "ClickHouse Dev Environment Reset"
echo "=========================================="
echo ""
echo "⚠️  WARNING: This will DELETE ALL ClickHouse data!"
echo ""
read -p "Are you sure you want to continue? (yes/no): " confirm

if [ "$confirm" != "yes" ]; then
    echo "❌ Aborted."
    exit 0
fi

echo ""
echo "🛑 Stopping ClickHouse container..."
docker-compose -f docker-compose.dev.yml stop clickhouse clickhouse-analytics-worker

echo ""
echo "🗑️  Removing ClickHouse container..."
docker-compose -f docker-compose.dev.yml rm -f clickhouse clickhouse-analytics-worker

echo ""
echo "📦 Removing ClickHouse volume..."
docker volume rm llm-gateway_clickhouse_dev_data 2>/dev/null || echo "   (Volume not found, skipping)"

echo ""
echo "✅ ClickHouse reset complete!"
echo ""
echo "📋 Next steps:"
echo "   1. Start ClickHouse: docker-compose -f docker-compose.dev.yml up -d clickhouse"
echo "   2. Wait 10 seconds for initialization"
echo "   3. Verify schema: ./scripts/verify_clickhouse_schema.sh"
echo ""
