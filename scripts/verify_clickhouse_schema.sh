#!/bin/bash
# ============================================================================
# Verify ClickHouse Schema
# ============================================================================
# Purpose: Check if ClickHouse tables are created with correct schema
#
# Usage:
#   ./scripts/verify_clickhouse_schema.sh
# ============================================================================

set -e

echo "=========================================="
echo "ClickHouse Schema Verification"
echo "=========================================="
echo ""

# Check if ClickHouse container is running
if ! docker ps | grep -q "llm-gateway-dev-clickhouse"; then
    echo "❌ ClickHouse container is not running!"
    echo "   Start it with: docker-compose -f docker-compose.dev.yml up -d clickhouse"
    exit 1
fi

echo "✅ ClickHouse container is running"
echo ""

# Function to run ClickHouse query
run_query() {
    docker exec llm-gateway-dev-clickhouse clickhouse-client --query "$1" 2>&1
}

echo "📊 Checking database..."
DB_EXISTS=$(run_query "SHOW DATABASES" | grep -c "llm_gateway" || true)
if [ "$DB_EXISTS" -eq 0 ]; then
    echo "❌ Database 'llm_gateway' not found!"
    exit 1
fi
echo "   ✓ Database: llm_gateway"
echo ""

echo "📋 Checking tables..."
TABLES=$(run_query "SHOW TABLES FROM llm_gateway")
echo "$TABLES" | while read -r table; do
    echo "   ✓ Table: $table"
done
echo ""

echo "🔍 Verifying llm_usage_logs schema..."
SCHEMA=$(run_query "DESCRIBE llm_gateway.llm_usage_logs")

if echo "$SCHEMA" | grep -q "group_id"; then
    echo "   ✓ Column 'group_id' found"
else
    echo "   ❌ Column 'group_id' NOT FOUND!"
    echo "   Schema:"
    echo "$SCHEMA"
    exit 1
fi

if echo "$SCHEMA" | grep -q "group_name"; then
    echo "   ✓ Column 'group_name' found"
else
    echo "   ❌ Column 'group_name' NOT FOUND!"
    exit 1
fi

if echo "$SCHEMA" | grep -q "team_id"; then
    echo "   ⚠️  OLD Column 'team_id' found (migration needed!)"
    exit 1
fi

echo ""
echo "🔍 Checking materialized views..."
MVS=$(run_query "SHOW TABLES FROM llm_gateway" | grep "_mv$" || true)
if [ -z "$MVS" ]; then
    echo "   ⚠️  No materialized views found"
else
    echo "$MVS" | while read -r mv; do
        echo "   ✓ Materialized View: $mv"
    done
fi

echo ""
echo "🔍 Checking indexes..."
INDEXES=$(run_query "SELECT name FROM system.data_skipping_indices WHERE database = 'llm_gateway' AND table = 'llm_usage_logs'")
if [ -z "$INDEXES" ]; then
    echo "   ⚠️  No indexes found (they may be creating in background)"
else
    echo "$INDEXES" | while read -r idx; do
        echo "   ✓ Index: $idx"
    done
fi

echo ""
echo "📊 Table row counts:"
run_query "
    SELECT
        table,
        formatReadableQuantity(total_rows) as rows,
        formatReadableSize(total_bytes) as size
    FROM system.tables
    WHERE database = 'llm_gateway'
      AND engine != 'Null'
    ORDER BY table
    FORMAT Pretty
"

echo ""
echo "✅ ClickHouse schema verification complete!"
echo ""
echo "💡 Next steps:"
echo "   - Insert test data: ./scripts/insert_clickhouse_test_data.sh"
echo "   - Start worker: docker-compose -f docker-compose.dev.yml up -d clickhouse-analytics-worker"
echo ""
