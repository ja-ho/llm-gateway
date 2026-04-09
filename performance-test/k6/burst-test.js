/**
 * Burst Test - Auto-scaling Target (버스트 피크 대응)
 *
 * Purpose: Simulate burst peak load at 800 TPS
 * Category: OPERATIONAL+ (Auto-scaling validation)
 * Duration: 15 minutes
 * Users: 4,800 concurrent users (burst scenario)
 * Pattern: 85% chat, 10% streaming, 5% auth
 *
 * Calculation (Coding Agent Method):
 *   TPS = Active Users × (Calls per Minute / 60)
 *   800 TPS = 4,800 users × (10 calls/min / 60 sec)
 *   Think Time = 60 / 10 = 6초 (분당 10회 호출)
 *
 * Scenario: 신제품 출시일, 긴급 핫픽스 배포 등
 *
 * Run:
 *   k6 run k6/burst-test.js
 *   TARGET_ENV=staging k6 run k6/burst-test.js
 */

import http from 'k6/http';
import { check, sleep } from 'k6';
import { Rate, Trend, Counter } from 'k6/metrics';
import { randomString, randomIntBetween, randomItem } from 'https://jslib.k6.io/k6-utils/1.2.0/index.js';
import { TARGET, GOALS, WORKLOAD, THRESHOLDS, TEST_MODELS, TEST_PROMPTS, displayConfig } from '../config.js';

// Custom metrics
const authOverhead = new Trend('auth_overhead_ms');
const errorRate = new Rate('errors');
const chatRequests = new Counter('chat_requests');
const streamRequests = new Counter('stream_requests');
const actualTPS = new Counter('actual_tps');

// Calculate user distribution for 800 TPS target (4,800 burst users)
// TPS = Users × (Calls/Min ÷ 60)  →  800 = 4,800 × (10 ÷ 60)
const TOTAL_USERS = 4800;  // Burst peak users (분당 10회 호출 → 800 TPS)
const CHAT_USERS = Math.floor(TOTAL_USERS * 0.85);      // 4,080 users (85%)
const STREAM_USERS = Math.floor(TOTAL_USERS * 0.10);    // 480 users (10%)
const AUTH_USERS = Math.floor(TOTAL_USERS * 0.05);      // 240 users (5%)

// Test configuration
export const options = {
  scenarios: {
    // Scenario 1: Chat completion (85% of traffic)
    chat_users: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '3m', target: CHAT_USERS },    // Ramp up to 4,080
        { duration: '9m', target: CHAT_USERS },    // Steady state
        { duration: '2m', target: 0 },             // Ramp down
      ],
      gracefulRampDown: '30s',
      exec: 'chatScenario',
    },

    // Scenario 2: Streaming (10% of traffic)
    streaming_users: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '3m', target: STREAM_USERS },  // Ramp up to 480
        { duration: '9m', target: STREAM_USERS },  // Steady state
        { duration: '2m', target: 0 },             // Ramp down
      ],
      gracefulRampDown: '30s',
      exec: 'streamingScenario',
    },

    // Scenario 3: Auth (5% of traffic)
    auth_users: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '3m', target: AUTH_USERS },    // Ramp up to 240
        { duration: '9m', target: AUTH_USERS },    // Steady state
        { duration: '2m', target: 0 },             // Ramp down
      ],
      gracefulRampDown: '30s',
      exec: 'authScenario',
    },
  },

  thresholds: THRESHOLDS.operational,  // Strict operational thresholds
};

const BASE_URL = TARGET.gateway_url;
const AUTH_URL = TARGET.auth_url;

export function setup() {
  displayConfig();
  console.log('\n🔥 Burst Test Configuration (AUTO-SCALING TARGET):');
  console.log(`  Total Users:    ${TOTAL_USERS.toLocaleString()}`);
  console.log(`  Chat Users:     ${CHAT_USERS.toLocaleString()} (${(CHAT_USERS/TOTAL_USERS*100).toFixed(0)}%)`);
  console.log(`  Stream Users:   ${STREAM_USERS.toLocaleString()} (${(STREAM_USERS/TOTAL_USERS*100).toFixed(0)}%)`);
  console.log(`  Auth Users:     ${AUTH_USERS.toLocaleString()} (${(AUTH_USERS/TOTAL_USERS*100).toFixed(0)}%)`);
  console.log(`  Expected TPS:   ~${GOALS.extreme.burst_tps} req/s (분당 10회 호출)`);
  console.log(`  Think Time:     ${WORKLOAD.think_time_min}-${WORKLOAD.think_time_max}s (avg ${WORKLOAD.think_time_avg}s)`);
  console.log(`  Purpose:        Auto-scaling validation (신제품 출시, 긴급 핫픽스)`);
  console.log('');
}

const MODELS = TEST_MODELS;
const PROMPTS = TEST_PROMPTS;

// Helper function to get JWT token
function getJWTToken(userId) {
  const startTime = Date.now();

  const res = http.post(
    `${AUTH_URL}/auth/token`,
    JSON.stringify({
      user_id: userId,
      email: `${userId}@test.com`,
    }),
    {
      headers: { 'Content-Type': 'application/json' },
      tags: { name: 'auth' },
    }
  );

  const authTime = Date.now() - startTime;
  authOverhead.add(authTime);

  if (res.status === 200) {
    return res.json('access_token');
  }

  errorRate.add(1);
  return null;
}

// Scenario 1: Chat Completion (85%)
export function chatScenario() {
  const userId = `chat_user_${__VU}_${randomString(8)}`;
  const token = getJWTToken(userId);

  if (!token) {
    sleep(randomIntBetween(1, 3));
    return;
  }

  const headers = {
    'Content-Type': 'application/json',
    'Authorization': `Bearer ${token}`,
  };

  // Simulate 2-5 requests per session
  const requestCount = randomIntBetween(2, 5);

  for (let i = 0; i < requestCount; i++) {
    const res = http.post(
      `${BASE_URL}/v1/chat/completions`,
      JSON.stringify({
        model: randomItem(MODELS),
        messages: [
          { role: 'user', content: randomItem(PROMPTS) }
        ],
        max_tokens: randomIntBetween(50, 200),
        temperature: 0.7,
      }),
      {
        headers,
        tags: { name: 'chat_completion' },
      }
    );

    chatRequests.add(1);

    check(res, {
      'chat status ok': (r) => r.status === 200 || r.status === 429,
      'chat has response': (r) => r.status !== 200 || r.json('choices') !== undefined,
    }) || errorRate.add(1);

    // Think time: 분당 10회 호출 = 6초 간격 (범위: 3-8초)
    sleep(randomIntBetween(WORKLOAD.think_time_min, WORKLOAD.think_time_max));
  }
}

// Scenario 2: Streaming (10%)
export function streamingScenario() {
  const userId = `stream_user_${__VU}_${randomString(8)}`;
  const token = getJWTToken(userId);

  if (!token) {
    sleep(randomIntBetween(2, 5));
    return;
  }

  const headers = {
    'Content-Type': 'application/json',
    'Authorization': `Bearer ${token}`,
  };

  const res = http.post(
    `${BASE_URL}/v1/chat/completions`,
    JSON.stringify({
      model: randomItem(MODELS),
      messages: [
        { role: 'user', content: randomItem(PROMPTS) }
      ],
      max_tokens: 300,
      stream: true,
    }),
    {
      headers,
      tags: { name: 'streaming' },
      timeout: '60s',
    }
  );

  streamRequests.add(1);

  check(res, {
    'stream status ok': (r) => r.status === 200 || r.status === 429,
  }) || errorRate.add(1);

  sleep(randomIntBetween(5, 15));
}

// Scenario 3: Auth-heavy (5%)
export function authScenario() {
  const userId = `auth_user_${__VU}_${randomString(8)}`;

  // Repeatedly authenticate (simulates token refresh, multiple devices, etc.)
  for (let i = 0; i < 3; i++) {
    const token = getJWTToken(userId);

    if (token) {
      // Make a quick authenticated request
      const res = http.get(`${BASE_URL}/v1/models`, {
        headers: {
          'Authorization': `Bearer ${token}`,
        },
        tags: { name: 'list_models' },
      });

      check(res, {
        'models list ok': (r) => r.status === 200,
      }) || errorRate.add(1);
    }

    sleep(randomIntBetween(1, 2));
  }

  sleep(randomIntBetween(5, 10));
}

export function handleSummary(data) {
  console.log('📊 Burst Test Summary:');
  console.log(`   Total Requests: ${data.metrics.http_reqs.values.count}`);
  console.log(`   Chat Requests: ${data.metrics.chat_requests ? data.metrics.chat_requests.values.count : 0}`);
  console.log(`   Stream Requests: ${data.metrics.stream_requests ? data.metrics.stream_requests.values.count : 0}`);
  console.log(`   Actual TPS: ${data.metrics.http_reqs.values.rate.toFixed(2)} req/s`);
  console.log(`   Error Rate: ${(data.metrics.errors.values.rate * 100).toFixed(2)}%`);
  console.log(`   p95 Latency: ${data.metrics.http_req_duration.values['p(95)'].toFixed(2)}ms`);
  console.log(`   Auth Overhead p95: ${data.metrics.auth_overhead_ms ? data.metrics.auth_overhead_ms.values['p(95)'].toFixed(2) : 'N/A'}ms`);

  const actualTPS = data.metrics.http_reqs.values.rate;
  const targetTPS = GOALS.extreme.burst_tps;

  if (actualTPS >= targetTPS * 0.9) {
    console.log(`\n✅ Burst test PASSED: ${actualTPS.toFixed(0)} TPS (target: ${targetTPS})`);
  } else {
    console.log(`\n⚠️  Burst test WARNING: ${actualTPS.toFixed(0)} TPS (target: ${targetTPS})`);
  }

  return {
    'stdout': JSON.stringify(data, null, 2),
  };
}
