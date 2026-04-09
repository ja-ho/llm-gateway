/**
 * Smoke Test - Quick sanity check
 *
 * Purpose: Verify basic functionality before running longer tests
 * Duration: 1 minute
 * Users: 10 users
 * Use Case: CI/CD pipeline, quick validation
 *
 * Run:
 *   k6 run k6/smoke-test.js
 *   TARGET_ENV=staging k6 run k6/smoke-test.js
 */

import http from 'k6/http';
import { check, sleep } from 'k6';
import { Rate } from 'k6/metrics';
import { TARGET, THRESHOLDS, displayConfig } from '../config.js';

// Custom metrics
const errorRate = new Rate('errors');

// Test configuration
export const options = {
  stages: [
    { duration: '30s', target: 10 },  // Ramp up to 10 users
    { duration: '30s', target: 10 },  // Stay at 10 users
  ],
  thresholds: {
    ...THRESHOLDS,
    'http_req_failed': ['rate<0.01'],     // Relaxed for smoke test (1%)
    'errors': ['rate<0.01'],
  },
};

const BASE_URL = TARGET.gateway_url;
const AUTH_URL = TARGET.auth_url;

// Test data
let jwtToken = null;

export function setup() {
  displayConfig();
  console.log('\n🔥 Smoke Test Starting');

  // Get JWT token for authenticated requests
  const authRes = http.post(`${AUTH_URL}/auth/token`, JSON.stringify({
    user_id: 'smoke_test_user',
    email: 'smoke@test.com',
  }), {
    headers: { 'Content-Type': 'application/json' },
  });

  if (authRes.status === 200) {
    const token = authRes.json('access_token');
    console.log('✅ Authentication successful');
    return { token };
  } else {
    console.error('❌ Authentication failed');
    return { token: null };
  }
}

export default function (data) {
  const headers = {
    'Content-Type': 'application/json',
    'Authorization': data.token ? `Bearer ${data.token}` : '',
  };

  // Test 1: Health check
  const healthRes = http.get(`${AUTH_URL}/health`);
  check(healthRes, {
    'health check status is 200': (r) => r.status === 200,
  }) || errorRate.add(1);

  sleep(0.5);

  // Test 2: List models (authenticated)
  const modelsRes = http.get(`${BASE_URL}/v1/models`, { headers });
  check(modelsRes, {
    'list models status is 200': (r) => r.status === 200,
  }) || errorRate.add(1);

  sleep(0.5);

  // Test 3: Simple chat completion
  const chatRes = http.post(
    `${BASE_URL}/v1/chat/completions`,
    JSON.stringify({
      model: 'claude-3-haiku-20240307',
      messages: [
        { role: 'user', content: 'Hello, this is a smoke test' }
      ],
      max_tokens: 50,
    }),
    { headers }
  );

  check(chatRes, {
    'chat completion status is 200 or 429': (r) => r.status === 200 || r.status === 429,
    'chat response has choices': (r) => r.status !== 200 || r.json('choices') !== undefined,
  }) || errorRate.add(1);

  sleep(1);
}

export function teardown(data) {
  console.log('✅ Smoke Test Complete');
}
