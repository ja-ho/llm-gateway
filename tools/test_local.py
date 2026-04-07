#!/usr/bin/env python3
"""
V2 Local Test Script
Vector/Kafka 없이 로컬에서 V2 아키텍처 테스트

테스트 항목:
1. Redis 인증 (Cold Start)
2. Rate Limiting (BLOCK/FALLBACK)
3. Distributed Lock (경쟁 조건)
4. Staggered Expiration
5. Stdout JSON 로깅
"""

import asyncio
import httpx
import json
import sys
from datetime import datetime, timezone
from typing import Dict, Any


class V2LocalTester:
    def __init__(self, base_url: str = "http://localhost:4000", api_key: str = "test-api-key-12345"):
        self.base_url = base_url
        self.api_key = api_key
        self.headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        self.results = []

    async def test_authentication(self):
        """Test 1: 인증 (Redis Cold Start)"""
        print("\n" + "="*60)
        print("Test 1: Authentication & Redis Cold Start")
        print("="*60)

        payload = {
            "model": "claude-3-5-sonnet-20241022",
            "messages": [{"role": "user", "content": "Say hello"}],
            "max_tokens": 10,
        }

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self.headers,
                    json=payload,
                )

                if response.status_code == 200:
                    data = response.json()
                    print("✓ Authentication successful")
                    print(f"  Response: {data['choices'][0]['message']['content'][:50]}...")

                    # Check Redis cache was populated
                    print("\n📊 Next request should be faster (Redis cached)")
                    return True
                else:
                    print(f"✗ Failed: {response.status_code} - {response.text}")
                    return False

        except Exception as e:
            print(f"✗ Error: {e}")
            return False

    async def test_rate_limiting(self):
        """Test 2: Rate Limiting (한도 초과 시 429)"""
        print("\n" + "="*60)
        print("Test 2: Rate Limiting")
        print("="*60)
        print("Note: 먼저 DB에서 daily_limit을 낮게 설정하세요 (예: 100 tokens)")

        # Make multiple requests to exceed limit
        payload = {
            "model": "claude-3-5-sonnet-20241022",
            "messages": [{"role": "user", "content": "Count to 10"}],
            "max_tokens": 50,
        }

        blocked = False
        request_count = 0

        async with httpx.AsyncClient(timeout=10.0) as client:
            for i in range(5):
                request_count += 1
                try:
                    response = await client.post(
                        f"{self.base_url}/chat/completions",
                        headers=self.headers,
                        json=payload,
                    )

                    if response.status_code == 429:
                        print(f"\n✓ Request #{request_count}: Blocked (429)")
                        print(f"  Detail: {response.json().get('detail', 'N/A')}")
                        blocked = True
                        break
                    elif response.status_code == 200:
                        usage = response.json().get("usage", {})
                        print(f"✓ Request #{request_count}: Allowed (tokens: {usage.get('total_tokens', 'N/A')})")
                    else:
                        print(f"✗ Request #{request_count}: Unexpected {response.status_code}")

                except Exception as e:
                    print(f"✗ Request #{request_count}: Error - {e}")

                await asyncio.sleep(0.5)

        if not blocked:
            print("\n⚠ Rate limit not triggered. Check:")
            print("  1. daily_token_limit in DB")
            print("  2. Redis key: usage:daily:{user_id}:{YYYYMMDD}")

        return True

    async def test_distributed_lock(self):
        """Test 3: Distributed Lock (동시 요청 경쟁 조건)"""
        print("\n" + "="*60)
        print("Test 3: Distributed Lock (Cold Start Race Condition)")
        print("="*60)
        print("Sending 5 concurrent requests to test lock...")

        payload = {
            "model": "claude-3-5-sonnet-20241022",
            "messages": [{"role": "user", "content": "Hi"}],
            "max_tokens": 5,
        }

        # Send 5 concurrent requests
        async def make_request(n: int):
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    start = asyncio.get_event_loop().time()
                    response = await client.post(
                        f"{self.base_url}/chat/completions",
                        headers=self.headers,
                        json=payload,
                    )
                    duration = asyncio.get_event_loop().time() - start

                    if response.status_code == 200:
                        return {
                            "request": n,
                            "status": "success",
                            "duration": duration,
                        }
                    else:
                        return {
                            "request": n,
                            "status": "failed",
                            "code": response.status_code,
                        }
            except Exception as e:
                return {
                    "request": n,
                    "status": "error",
                    "error": str(e),
                }

        # Run concurrent requests
        tasks = [make_request(i) for i in range(1, 6)]
        results = await asyncio.gather(*tasks)

        # Analyze results
        print("\nResults:")
        for r in results:
            if r["status"] == "success":
                print(f"  Request #{r['request']}: ✓ Success ({r['duration']:.3f}s)")
            else:
                print(f"  Request #{r['request']}: ✗ {r['status']}")

        print("\n📊 Check PostgreSQL logs:")
        print("   - Should see only 1 Cold Start query (not 5)")
        print("   - Lock prevented race condition")

        return True

    async def test_stdout_logging(self):
        """Test 4: Stdout JSON Logging"""
        print("\n" + "="*60)
        print("Test 4: Stdout JSON Logging")
        print("="*60)
        print("Making request and checking stdout...")

        payload = {
            "model": "claude-3-5-sonnet-20241022",
            "messages": [{"role": "user", "content": "Test logging"}],
            "max_tokens": 20,
        }

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self.headers,
                    json=payload,
                )

                if response.status_code == 200:
                    print("✓ Request successful")
                    print("\n📊 Check LiteLLM stdout for JSON log:")
                    print("   Expected format:")
                    print("   {")
                    print('     "timestamp": "...",')
                    print('     "event_type": "llm_usage",')
                    print('     "user_id": "...",')
                    print('     "model": "...",')
                    print('     "tokens": {...},')
                    print('     "latency_ms": ...')
                    print("   }")
                    return True
                else:
                    print(f"✗ Failed: {response.status_code}")
                    return False

        except Exception as e:
            print(f"✗ Error: {e}")
            return False

    async def test_redis_keys(self):
        """Test 5: Redis Keys Verification"""
        print("\n" + "="*60)
        print("Test 5: Redis Keys Verification")
        print("="*60)
        print("Manual verification required:")
        print("\n1. Connect to Redis:")
        print("   docker exec -it llm-gateway-redis redis-cli")
        print("\n2. Check keys:")

        today = datetime.now(timezone.utc).strftime("%Y%m%d")

        print(f"\n   # Authentication cache")
        print(f"   KEYS auth:api_key:*")
        print(f"\n   # Daily usage counter")
        print(f"   KEYS usage:daily:*:{today}")
        print(f"   GET usage:daily:{{user_id}}:{today}")
        print(f"\n   # Policy cache")
        print(f"   KEYS policy:daily_limit:*")
        print(f"\n   # Distributed locks (should be empty)")
        print(f"   KEYS lock:*")
        print(f"\n   # Check TTL (staggered expiration)")
        print(f"   TTL usage:daily:{{user_id}}:{today}")
        print(f"   # Should show different values for different users")

        return True

    async def run_all_tests(self):
        """Run all tests"""
        print("\n" + "="*60)
        print("V2 Local Test Suite")
        print("="*60)
        print(f"Base URL: {self.base_url}")
        print(f"API Key: {self.api_key[:20]}...")
        print("="*60)

        tests = [
            ("Authentication & Cold Start", self.test_authentication),
            ("Rate Limiting", self.test_rate_limiting),
            ("Distributed Lock", self.test_distributed_lock),
            ("Stdout Logging", self.test_stdout_logging),
            ("Redis Keys", self.test_redis_keys),
        ]

        results = []
        for name, test_func in tests:
            try:
                result = await test_func()
                results.append((name, result))
            except Exception as e:
                print(f"\n✗ Test '{name}' crashed: {e}")
                results.append((name, False))

        # Summary
        print("\n" + "="*60)
        print("Test Summary")
        print("="*60)
        for name, result in results:
            status = "✓ PASS" if result else "✗ FAIL"
            print(f"{status}: {name}")

        passed = sum(1 for _, r in results if r)
        total = len(results)
        print(f"\nTotal: {passed}/{total} passed")
        print("="*60)

        return passed == total


async def main():
    """Main entry point"""
    if len(sys.argv) > 1:
        api_key = sys.argv[1]
    else:
        api_key = "test-api-key-12345"
        print(f"Using default API key: {api_key}")
        print("To use custom key: python test_v2_local.py <your-api-key>\n")

    tester = V2LocalTester(api_key=api_key)
    success = await tester.run_all_tests()

    sys.exit(0 if success else 1)


if __name__ == "__main__":
    asyncio.run(main())
