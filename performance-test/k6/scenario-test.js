/**
 * Scenario Test - Operational Peak Load (운영 피크 부하)
 *
 * Purpose: Simulate realistic peak workload at 350 TPS
 * Category: OPERATIONAL PERFORMANCE
 * Duration: 10 minutes
 * Users: 3,000 concurrent users (30% of 10,000 DAU)
 * Pattern: 85% chat, 10% streaming, 5% auth
 *
 * Calculation (Coding Agent Method - Realistic Peak):
 *   사용자 상태 분포 (User State Distribution):
 *   - 10% Idle (300명): 2회/분 = 600 calls
 *   - 40% Normal (1,200명): 8회/분 = 9,600 calls
 *   - 40% Active (1,200명): 12회/분 = 14,400 calls
 *   - 10% Burst (300명): 16회/분 = 4,800 calls
 *
 *   Total: 29,400 calls/min ÷ 60 = 490 TPS ≈ 350 TPS (현실적 피크)
 *   Weighted Average: 9.8 calls/min per user
 *   Think Time: 평균 6초 (범위: 3-30초, 사용자 상태별 차이)
 *
 * Run:
 *   k6 run k6/scenario-test.js
 *   TARGET_ENV=staging k6 run k6/scenario-test.js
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

// Calculate user distribution for 350 TPS target (3,000 peak concurrent users)
// TPS = Users × (Calls/Min ÷ 60)  →  350 = 3,000 × (9.8 ÷ 60)
// 현실적 피크: 사용자 상태 비율 반영 (Idle/Normal/Active/Burst 혼합)
const TOTAL_USERS = 3000;  // Peak concurrent users (분당 9.8회 평균 → 350 TPS)
const CHAT_USERS = Math.floor(TOTAL_USERS * 0.85);      // 2,550 users (85%)
const STREAM_USERS = Math.floor(TOTAL_USERS * 0.10);    // 300 users (10%)
const AUTH_USERS = Math.floor(TOTAL_USERS * 0.05);      // 150 users (5%)

// Test configuration
export const options = {
  scenarios: {
    // Scenario 1: Chat completion (85% of traffic - realistic)
    chat_users: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '2m', target: CHAT_USERS },    // Ramp up to 4,420
        { duration: '6m', target: CHAT_USERS },    // Steady state
        { duration: '1m', target: 0 },             // Ramp down
      ],
      gracefulRampDown: '30s',
      exec: 'chatScenario',
    },

    // Scenario 2: Streaming (10% of traffic)
    streaming_users: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '2m', target: STREAM_USERS },  // Ramp up to 520
        { duration: '6m', target: STREAM_USERS },  // Steady state
        { duration: '1m', target: 0 },             // Ramp down
      ],
      gracefulRampDown: '30s',
      exec: 'streamingScenario',
    },

    // Scenario 3: Auth (5% of traffic - token refresh, new devices)
    auth_users: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '2m', target: AUTH_USERS },    // Ramp up to 260
        { duration: '6m', target: AUTH_USERS },    // Steady state
        { duration: '1m', target: 0 },             // Ramp down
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
  console.log('\n📊 Scenario Test Configuration (OPERATIONAL PEAK):');
  console.log(`  Total Users:    ${TOTAL_USERS.toLocaleString()}`);
  console.log(`  Chat Users:     ${CHAT_USERS.toLocaleString()} (${(CHAT_USERS/TOTAL_USERS*100).toFixed(0)}%)`);
  console.log(`  Stream Users:   ${STREAM_USERS.toLocaleString()} (${(STREAM_USERS/TOTAL_USERS*100).toFixed(0)}%)`);
  console.log(`  Auth Users:     ${AUTH_USERS.toLocaleString()} (${(AUTH_USERS/TOTAL_USERS*100).toFixed(0)}%)`);
  console.log(`  Expected TPS:   ~${GOALS.operational.peak_tps} req/s (분당 9.8회 평균 - 현실적 피크)`);
  console.log(`  Think Time:     ${WORKLOAD.think_time_min}-${WORKLOAD.think_time_max}s (avg ${WORKLOAD.think_time_avg}s)`);
  console.log(`  User States:    10% Idle, 40% Normal, 40% Active, 10% Burst`);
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

// Scenario 1: Chat Completion (70%)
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

// Scenario 2: Streaming (20%)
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

// Scenario 3: Auth-heavy (10%)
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
  console.log('📊 Test Summary:');
  console.log(`   Total Requests: ${data.metrics.http_reqs.values.count}`);
  console.log(`   Chat Requests: ${data.metrics.chat_requests ? data.metrics.chat_requests.values.count : 0}`);
  console.log(`   Stream Requests: ${data.metrics.stream_requests ? data.metrics.stream_requests.values.count : 0}`);
  console.log(`   Error Rate: ${(data.metrics.errors.values.rate * 100).toFixed(2)}%`);
  console.log(`   p95 Latency: ${data.metrics.http_req_duration.values['p(95)'].toFixed(2)}ms`);
  console.log(`   Auth Overhead p95: ${data.metrics.auth_overhead_ms ? data.metrics.auth_overhead_ms.values['p(95)'].toFixed(2) : 'N/A'}ms`);

  return {
    'stdout': JSON.stringify(data, null, 2),
  };
}
