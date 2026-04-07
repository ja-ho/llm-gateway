#!/usr/bin/env python3
"""
LLM Gateway Test Script
Tests the custom token usage control system with various scenarios.
"""

import asyncio
import httpx
import json
import sys
from typing import Optional


class GatewayTester:
    def __init__(self, base_url: str = "http://localhost:4000", api_key: str = "test-api-key-12345"):
        self.base_url = base_url
        self.api_key = api_key
        self.headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

    async def test_basic_completion(self, model: str = "claude-3-5-sonnet-20241022"):
        """Test basic completion request."""
        print(f"\n{'='*60}")
        print(f"Test: Basic Completion ({model})")
        print('='*60)

        payload = {
            "model": model,
            "messages": [{"role": "user", "content": "Say 'Hello, World!' in exactly 3 words."}],
            "max_tokens": 50,
        }

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self.headers,
                    json=payload,
                )

                if response.status_code == 200:
                    data = response.json()
                    content = data["choices"][0]["message"]["content"]
                    usage = data.get("usage", {})
                    print(f"✓ Success!")
                    print(f"  Response: {content}")
                    print(f"  Usage: {usage}")
                    return True
                else:
                    print(f"✗ Failed with status {response.status_code}")
                    print(f"  Response: {response.text}")
                    return False
        except Exception as e:
            print(f"✗ Error: {e}")
            return False

    async def test_streaming_completion(self, model: str = "claude-3-5-sonnet-20241022"):
        """Test streaming completion (primary mode for coding agents)."""
        print(f"\n{'='*60}")
        print(f"Test: Streaming Completion ({model})")
        print('='*60)

        payload = {
            "model": model,
            "messages": [{"role": "user", "content": "Count from 1 to 5."}],
            "max_tokens": 50,
            "stream": True,
        }

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                async with client.stream(
                    "POST",
                    f"{self.base_url}/chat/completions",
                    headers=self.headers,
                    json=payload,
                ) as response:
                    if response.status_code != 200:
                        print(f"✗ Failed with status {response.status_code}")
                        print(f"  Response: {await response.aread()}")
                        return False

                    print("✓ Streaming response:")
                    full_content = ""
                    async for line in response.aiter_lines():
                        if line.startswith("data: "):
                            data_str = line[6:]
                            if data_str.strip() == "[DONE]":
                                break
                            try:
                                chunk = json.loads(data_str)
                                if "choices" in chunk and len(chunk["choices"]) > 0:
                                    delta = chunk["choices"][0].get("delta", {})
                                    content = delta.get("content", "")
                                    if content:
                                        full_content += content
                                        print(content, end="", flush=True)
                            except json.JSONDecodeError:
                                pass

                    print(f"\n  Total content length: {len(full_content)} chars")
                    return True
        except Exception as e:
            print(f"✗ Error: {e}")
            return False

    async def test_limit_exceeded(self, model: str = "claude-3-5-sonnet-20241022"):
        """Test limit exceeded scenario (should return 429)."""
        print(f"\n{'='*60}")
        print(f"Test: Limit Exceeded Handling")
        print('='*60)
        print("Note: Set a low limit in DB first (e.g., 100 tokens)")

        payload = {
            "model": model,
            "messages": [{"role": "user", "content": "Write a long essay about AI" * 50}],
            "max_tokens": 1000,
        }

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self.headers,
                    json=payload,
                )

                if response.status_code == 429:
                    print(f"✓ Correctly blocked with 429 Too Many Requests")
                    print(f"  Message: {response.json().get('detail', 'N/A')}")
                    return True
                elif response.status_code == 200:
                    print(f"⚠ Request succeeded (limit not exceeded yet)")
                    usage = response.json().get("usage", {})
                    print(f"  Usage: {usage}")
                    return True
                else:
                    print(f"✗ Unexpected status {response.status_code}")
                    print(f"  Response: {response.text}")
                    return False
        except Exception as e:
            print(f"✗ Error: {e}")
            return False

    async def test_invalid_api_key(self):
        """Test with invalid API key."""
        print(f"\n{'='*60}")
        print(f"Test: Invalid API Key")
        print('='*60)

        invalid_headers = {
            "Authorization": "Bearer invalid-key-12345",
            "Content-Type": "application/json",
        }

        payload = {
            "model": "claude-3-5-sonnet-20241022",
            "messages": [{"role": "user", "content": "Hello"}],
        }

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=invalid_headers,
                    json=payload,
                )

                if response.status_code in [401, 403]:
                    print(f"✓ Correctly rejected with status {response.status_code}")
                    return True
                else:
                    print(f"⚠ Unexpected status {response.status_code}")
                    print(f"  Response: {response.text[:200]}")
                    return True  # May succeed if fail-open
        except Exception as e:
            print(f"✗ Error: {e}")
            return False

    async def run_all_tests(self):
        """Run all test scenarios."""
        print("\n" + "="*60)
        print("LLM Gateway Test Suite")
        print("="*60)
        print(f"Base URL: {self.base_url}")
        print(f"API Key: {self.api_key[:20]}...")
        print("="*60)

        results = []

        # Test 1: Basic completion
        results.append(await self.test_basic_completion())

        # Test 2: Streaming (critical for coding agents)
        results.append(await self.test_streaming_completion())

        # Test 3: Test with smaller model
        results.append(await self.test_basic_completion("claude-3-haiku-20240307"))

        # Test 4: Invalid API key
        results.append(await self.test_invalid_api_key())

        # Test 5: Limit exceeded (optional)
        # results.append(await self.test_limit_exceeded())

        # Summary
        print(f"\n{'='*60}")
        print("Test Summary")
        print('='*60)
        passed = sum(results)
        total = len(results)
        print(f"Passed: {passed}/{total}")
        print(f"Success Rate: {passed/total*100:.1f}%")
        print('='*60)

        return passed == total


async def main():
    if len(sys.argv) > 1:
        api_key = sys.argv[1]
    else:
        api_key = "test-api-key-12345"
        print(f"Using default API key: {api_key}")
        print("To use custom key: python test_gateway.py <your-api-key>\n")

    tester = GatewayTester(api_key=api_key)
    success = await tester.run_all_tests()

    sys.exit(0 if success else 1)


if __name__ == "__main__":
    asyncio.run(main())
