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

**Date:** 2026-04-13
**Version:** v2.2 (Custom Callback + Redis Manager Critical Fixes)
