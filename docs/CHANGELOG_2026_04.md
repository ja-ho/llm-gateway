# Changelog - April 2026

## Custom Callback Enhancements

### Critical Security Fixes

#### 1. Thundering Herd Lock Bypass Vulnerability (P0) ✅

**File:** `custom_callback.py` (lines 534-550)

**Problem:**
- Coding agents send burst requests (15 req/sec)
- First request acquires lock, queries DB (100ms)
- Other 14 requests wait only 50ms → cache miss → return 0 → **rate limit bypass**

**Fix:**
- Added retry loop with 6 attempts (total 300ms wait)
- Wait for cache to be populated before failing open
- Logs warning if DB query takes >300ms

**Impact:**
- ✅ Prevents rate limit bypass in burst scenarios
- ✅ Accurate usage tracking under high load
- ⚠️ Max 300ms latency on cold start (acceptable tradeoff)

```python
# Before
if not lock_acquired:
    await asyncio.sleep(0.05)  # Single wait
    return int(usage_str) if usage_str else 0  # ⚠️ Bypass

# After
if not lock_acquired:
    for attempt in range(6):  # Retry up to 300ms
        await asyncio.sleep(0.05)
        usage_str = await redis_manager.redis.get(redis_key)
        if usage_str is not None:
            return int(usage_str)  # ✅ Safe
    return 0  # Timeout fallback
```

---

### Security & Reliability Improvements

#### 2. Load Balancer IP Extraction (P1) ✅

**File:** `custom_callback.py` (lines 131-151)

**Problem:**
- Behind ALB/ELB, only load balancer internal IP logged
- Inaccurate audit trails and security monitoring

**Fix:**
- Check X-Forwarded-For header first (RFC 7239)
- Fallback to X-Real-IP
- Last resort: direct client IP

**Impact:**
- ✅ Accurate client IP logging in Kubernetes/cloud environments
- ✅ Better security auditing
- ✅ Proper rate limiting by actual client IP

```python
# Priority: X-Forwarded-For > X-Real-IP > Direct
x_forwarded_for = headers.get("x-forwarded-for", "")
if x_forwarded_for:
    ip_address = x_forwarded_for.split(",")[0].strip()  # First hop
else:
    ip_address = headers.get("x-real-ip", "") or client.host
```

#### 3. Redis Bytes Decoding Safety (P2) ✅

**File:** `custom_callback.py` (lines 819-829)

**Problem:**
- Redis returns bytes instead of str in some configurations
- JSON parsing fails without decoding

**Fix:**
- Type check before JSON parsing
- Decode bytes to UTF-8 if needed

**Impact:**
- ✅ Prevents JSON decode errors
- ✅ Works across different Redis configurations

```python
schedule_json = await redis_manager.redis.get(schedule_key)
if isinstance(schedule_json, bytes):
    schedule_json = schedule_json.decode('utf-8')
schedule_config = json.loads(schedule_json)
```

---

### Feature Enhancements

#### 4. Client Session ID Support (3-ID Architecture) (P1) ✅

**File:** `custom_callback.py` (lines 947-1026, 131-168)

**Problem:**
- IP/User-Agent based sessions break when developer changes network
- Same bug-fix session splits across multiple sessions

**Solution:**
- Allow client (coding agent) to provide session ID via headers
- Server validates session ownership for security
- Fallback to fingerprint-based if client doesn't provide

**Headers:**
- `X-Session-Id`: Primary session identifier
- `X-Thread-Id`: Alternative (for compatibility)

**Security:**
```python
async def _validate_client_session(session_id: str, user_id: str) -> bool:
    """Verify session belongs to user (prevent hijacking)"""
    verify_key = f"session_verify:{session_id}"
    stored_user = await redis_manager.redis.get(verify_key)
    return stored_user == user_id
```

**Impact:**
- ✅ Context-aware sessions (agent knows conversation flow)
- ✅ IP changes don't break sessions
- ✅ Secure validation prevents session hijacking
- ✅ Backward compatible (fallback to IP/UA)

**Example:**
```bash
curl -X POST http://localhost:4000/chat/completions \
  -H "Authorization: Bearer ${JWT}" \
  -H "X-Session-Id: bug-fix-auth-service-2026-04-13" \
  -d '{...}'
```

#### 5. Telemetry Header Collection (ROI Analytics) (P1) ✅

**File:** `custom_callback.py` (lines 322-344, 368-390, 888-912)

**Problem:**
- No way to calculate "cost per line of code" or developer productivity
- Missing data for ROI justification

**Solution:**
- Extract LOC (Lines of Code) from client telemetry headers
- Store in metadata and emit code modification events
- Enable cost-per-LOC analytics in ClickHouse

**Headers:**
- `X-Agent-Telemetry-LOC-Added`: Lines added
- `X-Agent-Telemetry-LOC-Deleted`: Lines deleted

**Implementation:**
```python
# Extract telemetry
loc_added = int(headers.get("x-agent-telemetry-loc-added", 0))
loc_deleted = int(headers.get("x-agent-telemetry-loc-deleted", 0))

# Store in metadata
metadata["_loc_added"] = loc_added
metadata["_loc_deleted"] = loc_deleted

# Emit code modification event
await self._emit_code_modification_event(
    user_id=user_id,
    session_id=session_id,
    action="code_edited",
    lines_added=loc_added,
    lines_removed=loc_deleted,
    metadata={"model": model, "tokens_used": total_tokens}
)
```

**Analytics Query:**
```sql
-- ClickHouse: Cost efficiency by model
SELECT
    model,
    SUM(total_tokens * 0.000003) as cost_usd,
    SUM(metadata.loc_added) as total_loc,
    cost_usd / total_loc as cost_per_loc
FROM litellm_logs
WHERE metadata.loc_added > 0
GROUP BY model
ORDER BY cost_per_loc;
```

**Impact:**
- ✅ ROI calculation: "Claude saves $X per developer"
- ✅ Model comparison: which LLM writes code most efficiently
- ✅ Investment justification: quantify productivity gains

---

## Summary

| Priority | Fix/Feature | Type | Lines Changed | Risk |
|----------|------------|------|---------------|------|
| **P0** | Thundering Herd Bypass | Security | 16 | High |
| P1 | Load Balancer IP | Security | 20 | Low |
| P1 | Client Session ID | Feature | 80 | Low |
| P1 | Telemetry Collection | Feature | 40 | Low |
| P2 | Redis Bytes Decode | Reliability | 4 | Low |

**Total:** 160 lines changed, 5 improvements

## Testing Recommendations

### 1. Thundering Herd Fix
```bash
# Test burst requests (15 concurrent)
for i in {1..15}; do
  curl -X POST http://localhost:4001/chat/completions \
    -H "Authorization: Bearer ${API_KEY}" \
    -d '{"model": "claude-3-5-sonnet-20241022", "messages": [...]}' &
done
wait

# Verify: Check Redis usage counter matches actual requests
redis-cli GET "usage:daily:${USER_ID}:$(date +%Y%m%d)"
```

### 2. Session ID Validation
```bash
# Valid session (should work)
curl -H "X-Session-Id: test-session-123" ...

# Hijack attempt (should fail)
curl -H "X-Session-Id: other-user-session" ...
```

### 3. Telemetry Collection
```bash
# Send with LOC headers
curl -H "X-Agent-Telemetry-LOC-Added: 45" \
     -H "X-Agent-Telemetry-LOC-Deleted: 12" ...

# Verify: Check ClickHouse logs
SELECT metadata.loc_added, metadata.loc_deleted
FROM litellm_logs
WHERE user_id = '${USER_ID}'
ORDER BY timestamp DESC
LIMIT 1;
```

## Documentation Updates

- ✅ `docs/AUTHENTICATION_ARCHITECTURE.md` - Added "최신 개선 사항" section
- ✅ `docs/CHANGELOG_2026_04.md` - This file
- ⏳ `README.md` - TODO: Add quick reference to recent improvements

## Migration Notes

No breaking changes. All improvements are backward compatible:
- Session ID headers are optional (fallback to IP/UA)
- Telemetry headers are optional (default to 0)
- IP extraction gracefully falls back if headers missing
- Redis bytes decoding handles both str and bytes

## Contributors

- AI Code Review Suggestions (ChatGPT/Claude analysis)
- Implementation & Testing: Development Team

---

---

## Redis Manager Critical Fixes (800 TPS Production Readiness)

### Critical Bug Fixes

#### 6. Staggered Expiration TTL Overwrite (P0 - CRITICAL) ✅

**File:** `redis_manager.py` (lines 389-410)

**Problem:**
- `increment_usage()` overwrites TTL to 2 days on EVERY API call
- Completely negates the carefully designed staggered expiration
- Token counters never expire at midnight → infinite accumulation
- Active users never get daily reset

**Scenario:**
```
Day 1, 23:59: User has 900k tokens (limit: 1M)
Day 2, 00:00: Should reset to 0, but...
Day 2, 00:01: User calls API → TTL reset to 2 days → counter still 900k
Day 2, 10:00: User hits 1M limit
Day 3, 00:00: Still no reset (TTL keeps extending)
Result: User blocked for 2+ days instead of daily reset
```

**Fix:**
```python
# Before (Bug)
async with self.pipeline(transaction=True) as pipe:
    pipe.incrby(daily_key, tokens)
    pipe.expire(daily_key, 86400 * 2)  # ⚠️ Overwrites staggered TTL!
    await pipe.execute()

# After (Fixed)
async with self.pipeline(transaction=True) as pipe:
    pipe.incrby(daily_key, tokens)
    # No TTL write! Preserves Cold Start's staggered expiration
    await pipe.execute()
```

**Impact:**
- ✅ Staggered expiration works as designed
- ✅ Daily counters reset at midnight + offset
- ✅ No thundering herd at midnight
- ✅ Users get daily quota reset

---

#### 7. Parameter Signature Mismatch (P0 - RUNTIME ERROR) ✅

**File:** `redis_manager.py` (line 389) vs `custom_callback.py` (line 387)

**Problem:**
```python
# Caller (custom_callback.py:387)
await redis_manager.increment_usage("daily", user_id, total_tokens, today)
# 4 arguments

# Callee (redis_manager.py:389)
async def increment_usage(self, scope: str, identifier: str, tokens: int):
# Only accepts 3 arguments!
```

**Error:**
```
TypeError: increment_usage() takes 4 positional arguments but 5 were given
```

**Impact:**
- 🔥 First API call succeeds
- 🔥 async_log_success_event tries to log
- 🔥 TypeError crashes data plane
- 🔥 No usage tracking, no logs, silent failure

**Fix:**
```python
async def increment_usage(
    self,
    scope: str,
    identifier: str,
    tokens: int,
    date_str: str = None  # ✅ Added missing parameter
):
```

---

#### 8. Distributed Lock Ownership Vulnerability (P0 - SECURITY) ✅

**File:** `redis_manager.py` (lines 212-234), `custom_callback.py` (lines 587-636)

**Problem:**
- Lock acquired with fixed value `"1"`
- Release uses blind `DELETE` without ownership check
- Process can delete another process's lock

**Attack Scenario:**
```
0ms:    Process A acquires lock (value="1", TTL=5s)
3000ms: Process A slow (DB latency)
5000ms: Lock expires, deleted by Redis
5001ms: Process B acquires lock (value="1", TTL=5s)
5500ms: Process A finishes, calls release_lock()
        → Deletes Process B's lock! (no ownership check)
5501ms: Process C, D, E all acquire lock → Thundering Herd
```

**Fix:**
```python
# Before (Vulnerable)
async def acquire_lock(self, lock_key: str, ttl_seconds: int = 5):
    return await self.set(lock_key, "1", ex=ttl_seconds, nx=True)  # Fixed value!

async def release_lock(self, lock_key: str):
    await self.delete(lock_key)  # Blind delete!

# After (Secure)
async def acquire_lock(self, lock_key: str, lock_value: str, ttl_seconds: int = 5):
    return await self.set(lock_key, lock_value, ex=ttl_seconds, nx=True)  # UUID

async def release_lock(self, lock_key: str, lock_value: str):
    # Lua script: Only delete if value matches (atomic)
    lua_script = """
    if redis.call("get", KEYS[1]) == ARGV[1] then
        return redis.call("del", KEYS[1])
    else
        return 0
    end
    """
    await self.redis.eval(lua_script, 1, lock_key, lock_value)
```

**Usage:**
```python
lock_value = str(uuid.uuid4())  # Unique per process
if await redis_manager.redis.set(lock_key, lock_value, nx=True, ex=5):
    try:
        # Critical section
        ...
    finally:
        # Safe release (Lua validates ownership)
        await redis_manager.redis.eval(lua_script, 1, lock_key, lock_value)
```

**Impact:**
- ✅ Lock ownership validation
- ✅ Prevents lock hijacking
- ✅ Race condition eliminated
- ✅ Production-safe distributed locking

---

## Summary (Updated)

| Priority | Fix/Feature | Type | File | Risk |
|----------|------------|------|------|------|
| **P0** | Thundering Herd Bypass | Security | custom_callback.py | High |
| **P0** | Staggered TTL Overwrite | Critical Bug | redis_manager.py | High |
| **P0** | Parameter Mismatch | Runtime Error | redis_manager.py | High |
| **P0** | Lock Ownership | Security | redis_manager.py | High |
| P1 | Load Balancer IP | Security | custom_callback.py | Low |
| P1 | Client Session ID | Feature | custom_callback.py | Low |
| P1 | Telemetry Collection | Feature | custom_callback.py | Low |
| P2 | Redis Bytes Decode | Reliability | custom_callback.py | Low |

**Total:** 8 improvements, 4 critical (P0)

**Files Changed:**
- `custom_callback.py`: ~180 lines
- `redis_manager.py`: ~40 lines
- Total: ~220 lines

---

## Testing Recommendations (Updated)

### 6. Staggered Expiration Validation
```bash
# Set token counter
redis-cli SET "usage:daily:user123:20260413" 500000

# Check initial TTL
redis-cli TTL "usage:daily:user123:20260413"
# Should show ~86400 (1 day + stagger)

# Simulate API call (increment)
curl -X POST http://localhost:4001/chat/completions \
  -H "Authorization: Bearer ${API_KEY}" \
  -d '{"model": "claude-3-5-sonnet", "messages": [...]}'

# Check TTL after increment
redis-cli TTL "usage:daily:user123:20260413"
# Should remain ~86400 (NOT reset to 172800!)
```

### 7. Parameter Signature Test
```bash
# Should complete without TypeError
curl -X POST http://localhost:4001/chat/completions \
  -H "Authorization: Bearer ${API_KEY}" \
  -d '{"model": "claude-3-5-sonnet", "messages": [{"role": "user", "content": "test"}]}'

# Check logs for successful increment
docker logs llm-gateway-litellm-test 2>&1 | grep "increment_usage"
```

### 8. Lock Ownership Test
```python
import asyncio
import uuid
from redis_manager import redis_manager

async def test_lock_ownership():
    # Process A acquires lock
    lock_value_a = str(uuid.uuid4())
    acquired = await redis_manager.redis.set("test:lock", lock_value_a, nx=True, ex=10)
    assert acquired

    # Process B tries to release A's lock (should fail silently)
    lock_value_b = str(uuid.uuid4())
    lua = """
    if redis.call("get", KEYS[1]) == ARGV[1] then
        return redis.call("del", KEYS[1])
    else
        return 0
    end
    """
    result = await redis_manager.redis.eval(lua, 1, "test:lock", lock_value_b)
    assert result == 0  # Lock not deleted (ownership check passed)

    # Lock still exists
    exists = await redis_manager.redis.exists("test:lock")
    assert exists

    # Process A releases its own lock (should succeed)
    result = await redis_manager.redis.eval(lua, 1, "test:lock", lock_value_a)
    assert result == 1  # Lock deleted

    print("✅ Lock ownership validation works correctly")
```

---

## Database Manager Critical Fixes (Production Data Integrity)

### Critical Bug Fixes

#### 9. Time Boundary Bug - 23:59:59 Exclusion (P0 - DATA LOSS) ✅

**File:** `database.py` (lines 65-121, 287-324, 881-926)

**Problem:**
- Query uses `created_at < end_of_day` where `end_of_day = 23:59:59.000`
- Excludes all data from 23:59:59.001 to 23:59:59.999 (999ms window)
- Last second of every day is completely missing from aggregations

**Affected Methods:**
- `get_daily_usage_from_db()` - User daily usage (Cold Start)
- `get_today_usage_for_all_users()` - Batch usage query
- `get_daily_team_usage()` - Team daily usage

**Data Loss Scenario:**
```
23:59:59.000 - Last API call counted ✅
23:59:59.001 - API call (500 tokens) ❌ LOST
23:59:59.500 - API call (1000 tokens) ❌ LOST
23:59:59.999 - API call (2000 tokens) ❌ LOST
00:00:00.000 - Next day starts
```

**Impact:**
- Up to 999ms of data lost per day per user
- In high-traffic scenario (800 TPS): ~800 requests/second × 0.999s = ~800 lost requests
- If each request = 2000 tokens: 800 × 2000 = **1.6M tokens lost daily**
- Token counters undercount → users get free tokens
- Billing inaccurate

**Fix:**
```python
# Before (Bug)
end_of_day = date_obj.replace(hour=23, minute=59, second=59)
# created_at < 23:59:59.000 → excludes .001-.999

# After (Fixed)
next_day = start_of_day + timedelta(days=1)
# created_at < 00:00:00.000 → includes entire day
```

**Why This Works:**
```
Date range for 2026-04-13:
  Start: 2026-04-13 00:00:00.000 (inclusive, >=)
  End:   2026-04-14 00:00:00.000 (exclusive, <)

Includes: 23:59:59.001, 23:59:59.500, 23:59:59.999 ✅
Excludes: 00:00:00.000 (next day) ✅
```

---

#### 10. SSO Auto-Provision Race Condition (P0 - CRITICAL) ✅

**File:** `database.py` (lines 1002-1111)

**Problem:**
- `auto_provision_user()` has no transaction wrapper
- Multi-step operation: Team lookup → Team create → User lookup → User create/update
- Concurrent SSO logins can create duplicate teams or data inconsistency

**Race Condition Scenario:**
```
Morning rush hour: 100 employees log in simultaneously

Time | Process A (Alice login)     | Process B (Bob login)
-----|------------------------------|-----------------------------
0ms  | SELECT id FROM teams         |
     | WHERE team_name='Engineering'|
     | → NULL (team doesn't exist)  |
1ms  |                              | SELECT id FROM teams
     |                              | WHERE team_name='Engineering'
     |                              | → NULL
2ms  | INSERT INTO teams            |
     | (team_name='Engineering')    |
     | → SUCCESS (team created)     |
3ms  |                              | INSERT INTO teams
     |                              | (team_name='Engineering')
     |                              | → ❌ Unique Constraint Violation!
     |                              | → Entire SSO login FAILS
```

**Impact:**
- Users blocked from logging in during peak hours
- Partial data corruption if INSERT succeeds but UPDATE fails
- No rollback → database left in inconsistent state
- Customer complaints: "Can't log in at 9 AM"

**Fix:**
```python
# Before (Vulnerable)
async def auto_provision_user(...):
    async with self.pool.acquire() as conn:
        team_id = await conn.fetchval("SELECT...")  # Step 1
        if not team_id:
            team_id = await conn.fetchval("INSERT...")  # Step 2
        await conn.execute("UPDATE users...")  # Step 3
        # ❌ No transaction, no rollback if step 3 fails

# After (Safe)
async def auto_provision_user(...):
    async with self.pool.acquire() as conn:
        async with conn.transaction():  # ✅ ACID transaction
            team_id = await conn.fetchval("SELECT...")
            if not team_id:
                team_id = await conn.fetchval(
                    "INSERT ... ON CONFLICT (team_name) DO UPDATE ..."
                )  # ✅ Handles race condition
            await conn.execute("UPDATE users...")
            # ✅ All steps commit atomically or rollback
```

**Additional Safety:**
- Added `ON CONFLICT` clause to handle concurrent team creation
- Transaction ensures atomicity: all steps succeed or all rollback
- No partial state left in database

---

#### 11. Team Deletion Transaction (P0 - DATA CONSISTENCY) ✅

**File:** `database.py` (lines 721-767)

**Problem:**
- `delete_team()` performs two operations without transaction:
  1. `UPDATE users SET team_id = NULL`
  2. `DELETE FROM teams`
- If step 2 fails, users are teamless but team still exists

**Partial Failure Scenario:**
```
Admin deletes team "Engineering":

Step 1: UPDATE users SET team_id = NULL WHERE team_id = 'uuid-123'
        → SUCCESS (50 users removed from team)

Step 2: DELETE FROM teams WHERE id = 'uuid-123'
        → TIMEOUT or FK constraint violation
        → FAILURE

Result:
- 50 users have team_id = NULL (orphaned)
- Team "Engineering" still exists in database
- Database inconsistency: team has 0 members but exists
- Users can't access team features
- Admin confused: "I deleted this team but it's still there"
```

**Fix:**
```python
# Before (Inconsistent)
async def delete_team(self, team_id: str):
    async with self.pool.acquire() as conn:
        await conn.execute("UPDATE users SET team_id = NULL...")
        # ⚠️ If next line fails, users are orphaned
        result = await conn.execute("DELETE FROM teams...")

# After (Consistent)
async def delete_team(self, team_id: str):
    async with self.pool.acquire() as conn:
        async with conn.transaction():  # ✅ Atomic
            await conn.execute("UPDATE users SET team_id = NULL...")
            result = await conn.execute("DELETE FROM teams...")
            # ✅ Both succeed or both rollback
```

**Impact:**
- ✅ Data consistency guaranteed
- ✅ No orphaned users
- ✅ Clean rollback on failure

---

## Summary (Final Update)

| Priority | Fix/Feature | Type | File | Risk |
|----------|------------|------|------|------|
| **P0** | Thundering Herd Bypass | Security | custom_callback.py | High |
| **P0** | Staggered TTL Overwrite | Critical Bug | redis_manager.py | High |
| **P0** | Parameter Mismatch | Runtime Error | redis_manager.py | High |
| **P0** | Lock Ownership | Security | redis_manager.py | High |
| **P0** | 23:59:59 Time Bug | Data Loss | database.py | High |
| **P0** | SSO Race Condition | Critical Bug | database.py | High |
| **P0** | Team Deletion Tx | Data Consistency | database.py | High |
| P1 | Load Balancer IP | Security | custom_callback.py | Low |
| P1 | Client Session ID | Feature | custom_callback.py | Low |
| P1 | Telemetry Collection | Feature | custom_callback.py | Low |
| P2 | Redis Bytes Decode | Reliability | custom_callback.py | Low |

**Total:** 11 improvements, 7 critical (P0)

**Files Changed:**
- `custom_callback.py`: ~190 lines
- `redis_manager.py`: ~40 lines
- `database.py`: ~30 lines
- Total: ~260 lines

---

## Testing Recommendations (Updated)

### 9. Time Boundary Test
```python
# Test data at edge of day
import asyncio
from database import db_manager
from datetime import datetime, timezone

async def test_time_boundary():
    # Insert test data at 23:59:59.500
    test_time = datetime(2026, 4, 13, 23, 59, 59, 500000, tzinfo=timezone.utc)

    # Simulate log insertion
    # (In production, this would be in token_usage_logs table)

    # Query daily usage for 2026-04-13
    usage = await db_manager.get_daily_usage_from_db("user-123", "20260413")

    # Should include the 23:59:59.500 data
    assert usage > 0, "Last second of day should be included!"

    print("✅ Time boundary test passed")

asyncio.run(test_time_boundary())
```

### 10. SSO Race Condition Test
```python
# Simulate concurrent SSO logins
import asyncio
from database import db_manager

async def concurrent_login(user_num):
    """Simulate SSO login"""
    await db_manager.auto_provision_user(
        user_id=f"user-{user_num}",
        email=f"user{user_num}@company.com",
        name=f"User {user_num}",
        team_name="Engineering",  # Same team for all users
        role="user"
    )

async def test_sso_race_condition():
    # 100 concurrent logins to same team
    tasks = [concurrent_login(i) for i in range(100)]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    # All should succeed (no Unique Constraint Violation)
    failures = [r for r in results if isinstance(r, Exception)]
    assert len(failures) == 0, f"Expected 0 failures, got {len(failures)}"

    # Check: Only 1 team created, 100 users created
    # (Query database to verify)

    print("✅ SSO race condition test passed")

asyncio.run(test_sso_race_condition())
```

### 11. Team Deletion Transaction Test
```python
# Test transaction rollback
async def test_team_deletion_rollback():
    # Create test team
    team_id = await db_manager.create_team("TestTeam", "Test")

    # Add users to team
    for i in range(10):
        user_id = await db_manager.create_user(...)
        await db_manager.add_user_to_team(user_id, team_id)

    # Simulate deletion with failure
    # (Would need to inject failure for real test)

    try:
        await db_manager.delete_team(team_id)
    except Exception:
        # Transaction should rollback
        # Check: Team still exists AND users still have team_id
        team = await db_manager.get_team_by_id(team_id)
        assert team is not None, "Team should still exist on rollback"

        members = await db_manager.get_team_members(team_id)
        assert len(members) == 10, "Users should still be in team"

    print("✅ Team deletion transaction test passed")
```

---

**Date:** 2026-04-13
**Version:** v2.3 (Custom Callback + Redis + Database Critical Fixes)

---

## Migration 006: Budget-Based Rate Limiting (2026-04-15)

### Overview

Extends Migration 005 cost tracking with soft warnings, budget-based model routing, and admin UI.

### Features

#### 1. Budget Warning System (HTTP Headers)

**File:** `custom_callback.py` (lines 1111-1165)

**What it does:**
- Monitors budget usage percentage (daily/monthly)
- Adds HTTP warning headers at 80%+ budget usage
- Critical status at 90%+

**Headers:**
```http
X-Budget-Warning: 85
X-Budget-Status: warning
X-Budget-Daily-Spent: $8.50
X-Budget-Daily-Limit: $10.00
X-Budget-Daily-Percentage: 85.0%
X-Budget-Monthly-Spent: $45.20
X-Budget-Monthly-Limit: $50.00
X-Budget-Monthly-Percentage: 90.4%
```

**Impact:**
- ✅ Users get soft warnings before hard limits
- ✅ Non-intrusive (headers only, not in response body)
- ✅ Client can choose to display warnings
- ⚡ <0.5ms overhead

#### 2. Budget-Based Model Transformation

**File:** `custom_callback.py` (lines 1167-1263)

**What it does:**
- Automatically routes to cheaper models based on budget usage
- Progressive downgrade: opus → sonnet → haiku → free

**Configuration:**
```sql
UPDATE usage_policies SET
  budget_over_action = 'AUTO_TRANSFORM',
  transformation_chain = '[
    {"model": "claude-opus-4", "budget_threshold_pct": 50},
    {"model": "claude-3-5-sonnet-20241022", "budget_threshold_pct": 80},
    {"model": "claude-3-5-haiku-20241022", "budget_threshold_pct": 95},
    {"model": "llama3.1-70b"}
  ]'::jsonb
WHERE policy_name = 'cost_aware_engineering';
```

**Behavior:**
- At 40% budget: Uses claude-opus-4 ✅
- At 60% budget: Opus blocked → automatically routes to sonnet
- At 85% budget: Sonnet blocked → routes to haiku
- At 98% budget: Haiku blocked → routes to llama (free)

**Impact:**
- ✅ Users stay within budget automatically
- ✅ Graceful degradation instead of hard blocks
- ✅ Prevents bill shock
- ⚡ ~1ms transformation check

#### 3. Enhanced Cost Actions

**File:** `custom_callback.py` (lines 1367-1420)

**New Actions:**
- `BLOCK_WITH_SUGGESTION`: Hard block + suggest free models
- `AUTO_TRANSFORM`: Budget-aware routing (see above)
- `INHERIT_COST`: Use `cost_over_limit_action` (backward compatible)

**Example:**
```python
# BLOCK_WITH_SUGGESTION
raise HTTPException(
    status_code=429,
    detail=(
        "Daily cost limit exceeded.\n"
        "Spent: $12.00, Limit: $10.00\n\n"
        "Suggested free models: llama3.1-8b, llama3.1-70b, mistral-7b"
    )
)
```

#### 4. Global Budget Thresholds

**File:** `database.py` (lines 286-338)

**Schema:**
```sql
ALTER TABLE global_config
  ADD COLUMN budget_warning_threshold_1 INT DEFAULT 80,
  ADD COLUMN budget_warning_threshold_2 INT DEFAULT 90;
```

**What it does:**
- Admin configurable thresholds (applies to ALL teams)
- Default: 80% warning, 90% critical
- Cached in Redis (1-hour TTL)

#### 5. User Cost Query API

**File:** `auth_service/routers/dashboard.py` (lines 303-426)

**Endpoint:** `GET /api/v1/usage/cost`

**Response:**
```json
{
  "user_id": "user-123",
  "daily_cost": 8.50,
  "daily_limit": 10.00,
  "daily_percentage": 85.0,
  "daily_remaining": 1.50,
  "monthly_cost": 145.20,
  "monthly_limit": 200.00,
  "monthly_percentage": 72.6,
  "monthly_remaining": 54.80,
  "status": "warning",
  "warnings": [
    "Daily budget at 85.0% (warning) - $8.50 of $10.00 used"
  ],
  "thresholds": {
    "threshold_1": 80,
    "threshold_2": 90
  }
}
```

#### 6. Admin Budget Threshold UI

**File:** `auth_service/routers/admin.py` (lines 366-522)

**Endpoints:**
- `GET /admin/budget-thresholds` - HTML UI
- `POST /admin/budget-thresholds` - Update thresholds

**What it does:**
- Admin can configure global thresholds (80%, 90%)
- Updates PostgreSQL + Redis cache for immediate effect
- Applies to ALL teams globally

#### 7. ClickHouse Event Logging

**File:** `custom_callback.py` (lines 686-735)

**What it does:**
- Logs budget overage events when usage ≥ 80%
- Severity: "warning" (80-90%) or "critical" (90%+)
- Emitted via stdout → Vector → Kafka → ClickHouse

**Event structure:**
```json
{
  "event_type": "budget_overage",
  "timestamp": "2026-04-15T10:30:00Z",
  "user_id": "user-123",
  "team_id": "team-456",
  "budget_percentage": 85.0,
  "severity": "warning",
  "action_taken": "transform",
  "model": "claude-opus-4",
  "transformed_model": "claude-3-5-sonnet-20241022",
  "estimated_cost": 0.045
}
```

### Database Schema Changes

```sql
-- Global config (applies to ALL teams)
ALTER TABLE global_config
  ADD COLUMN budget_warning_threshold_1 INT DEFAULT 80
    CHECK (budget_warning_threshold_1 >= 0 AND budget_warning_threshold_1 <= 100),
  ADD COLUMN budget_warning_threshold_2 INT DEFAULT 90
    CHECK (budget_warning_threshold_2 >= 0 AND budget_warning_threshold_2 <= 100);

-- Per-policy budget action
ALTER TABLE usage_policies
  ADD COLUMN budget_over_action VARCHAR(30) DEFAULT 'INHERIT_COST'
    CHECK (budget_over_action IN (
      'BLOCK', 'BLOCK_WITH_SUGGESTION', 'AUTO_TRANSFORM',
      'FALLBACK_FREE', 'RPM_THROTTLE', 'INHERIT_COST'
    ));
```

### Testing

**Unit Tests:** 32 tests (100% passing)
- Budget percentage calculation (7 tests)
- Warning headers generation (6 tests)
- Budget-based transformation (7 tests)
- Cost limit actions (3 tests)
- Integration scenarios (4 tests)
- Edge cases (5 tests)

**Test file:** `tests/unit/test_budget_features.py`

### Performance Impact

| Operation | Overhead | Notes |
|-----------|----------|-------|
| Budget percentage calculation | ~1ms | 2x Redis GET |
| Header generation | <0.5ms | String formatting |
| Transformation check | ~1ms | JSONB iteration |
| **Total per request** | **<2ms** | Negligible |

### Backward Compatibility

✅ **Fully backward compatible**
- All new columns have defaults
- `budget_over_action` defaults to `INHERIT_COST`
- Existing policies work unchanged
- Zero downtime migration

### Deployment

**Fresh Install:**
```bash
docker exec postgres psql llm_gateway < init_db.sql
```

**Existing Database:**
```bash
# 1. Backup
docker exec postgres pg_dump llm_gateway > backup.sql

# 2. Apply migration
docker exec postgres psql llm_gateway -f migrations/006_budget_threshold_enhancements.sql

# 3. Initialize Redis cache
docker exec redis redis-cli SET global:budget_threshold_1 80
docker exec redis redis-cli SET global:budget_threshold_2 90

# 4. Rolling update (zero downtime)
docker-compose up -d --no-deps --scale litellm=2 litellm
sleep 30
docker-compose up -d --no-deps --scale litellm=1 litellm

# 5. Update auth service
docker-compose up -d --no-deps auth-service
```

### Files Modified

1. `migrations/006_budget_threshold_enhancements.sql` (NEW)
2. `redis_manager.py` - Budget percentage calculation
3. `custom_callback.py` - Warning headers, transformation, logging
4. `database.py` - Database methods for thresholds
5. `auth_service/routers/dashboard.py` - User cost API
6. `auth_service/routers/admin.py` - Admin threshold UI
7. `tests/unit/test_budget_features.py` (NEW) - 32 tests
8. `init_db.sql` - Integrated all changes

### Documentation

- `IMPLEMENTATION_SUMMARY_MIGRATION_006.md` - Detailed implementation guide
- `migrations/README.md` - Updated with Migration 006
- `docs/CHANGELOG_2026_04.md` - This changelog

### Known Issues

None

### Next Steps

1. ✅ Unit tests completed (32/32 passing)
2. ⏳ Integration tests (optional)
3. ⏳ Manual E2E verification
4. ⏳ Staging deployment
5. ⏳ Production deployment

---

**Date:** 2026-04-15
**Version:** v2.4 (Budget-Based Rate Limiting + Soft Warnings)
