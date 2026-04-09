/**
 * Stress Test - Extreme System Limit (극한 스트레스)
 *
 * Purpose: Test system under extreme burst load (all users in burst mode)
 * Category: EXTREME STRESS
 * Duration: 15 minutes
 * Users: 3,000 users (ALL in Burst state)
 * Goal: 800 TPS (모든 사용자가 Burst 상태)
 *
 * Calculation (Extreme - All Users Burst):
 *   모든 사용자 Burst 상태: 3,000명 × 16회/분 / 60 = 800 TPS
 *   Think Time: 3-4초 (60/16 = 3.75초, Burst 상태)
 *
 * Scenario: 신제품 출시, 긴급 핫픽스, 전사 이벤트 등
 *
 * Run: k6 run k6/stress-test.js
 */

import http from 'k6/http';
import { check, sleep } from 'k6';
import { Rate, Trend, Counter } from 'k6/metrics';
import { randomString, randomIntBetween, randomItem } from 'https://jslib.k6.io/k6-utils/1.2.0/index.js';

// Custom metrics
const authOverhead = new Trend('auth_overhead_ms');
const errorRate = new Rate('errors');
const rateLimited = new Counter('rate_limited_requests');
const successfulRequests = new Counter('successful_requests');

// Test configuration - Extreme stress (all users in burst mode)
export const options = {
  stages: [
    { duration: '2m', target: 3000 },    // Ramp up to 3,000 (all burst)
    { duration: '10m', target: 3000 },   // Steady state at 800 TPS ⭐
    { duration: '2m', target: 0 },       // Ramp down
  ],

  thresholds: {
    // Relaxed thresholds for extreme stress
    'http_req_duration': ['p(95)<5000'],        // Allow slower under stress
    'http_req_failed': ['rate<0.05'],           // Up to 5% failure ok
    'auth_overhead_ms': ['p(95)<50'],           // Auth should still be fast
  },
};

const BASE_URL = __ENV.BASE_URL || 'http://localhost:4000';
const AUTH_URL = __ENV.AUTH_URL || 'http://localhost:8000';

const MODELS = [
  'claude-3-haiku-20240307',  // Use cheaper models for stress test
  'gpt-3.5-turbo',
];

const PROMPTS = [
  'Hello',
  'Test',
  'Quick question',
];

// JWT token cache (per VU)
let cachedToken = null;
let tokenExpiry = 0;

function getJWTToken() {
  const now = Date.now();

  // Use cached token if still valid
  if (cachedToken && now < tokenExpiry) {
    return cachedToken;
  }

  const startTime = Date.now();
  const userId = `stress_user_${__VU}`;

  const res = http.post(
    `${AUTH_URL}/auth/token`,
    JSON.stringify({
      user_id: userId,
      email: `${userId}@test.com`,
    }),
    {
      headers: { 'Content-Type': 'application/json' },
      tags: { name: 'auth' },
      timeout: '10s',
    }
  );

  const authTime = Date.now() - startTime;
  authOverhead.add(authTime);

  if (res.status === 200) {
    cachedToken = res.json('access_token');
    tokenExpiry = now + 3600000; // 1 hour
    return cachedToken;
  }

  errorRate.add(1);
  return null;
}

export default function () {
  const token = getJWTToken();

  if (!token) {
    sleep(randomIntBetween(1, 2));
    return;
  }

  const headers = {
    'Content-Type': 'application/json',
    'Authorization': `Bearer ${token}`,
  };

  // Send chat request
  const res = http.post(
    `${BASE_URL}/v1/chat/completions`,
    JSON.stringify({
      model: randomItem(MODELS),
      messages: [
        { role: 'user', content: randomItem(PROMPTS) }
      ],
      max_tokens: 50,  // Keep it short
    }),
    {
      headers,
      tags: { name: 'chat_stress' },
      timeout: '30s',
    }
  );

  // Track different response types
  if (res.status === 200) {
    successfulRequests.add(1);
    check(res, {
      'response has choices': (r) => r.json('choices') !== undefined,
    }) || errorRate.add(1);
  } else if (res.status === 429) {
    rateLimited.add(1);
    // Rate limiting is expected under stress
  } else {
    errorRate.add(1);
  }

  // Think time: 분당 16회 호출 = 3.75초 간격 (Burst mode)
  // 극한 스트레스: 모든 사용자가 초집중 상태
  sleep(randomIntBetween(3, 4));
}

export function handleSummary(data) {
  const metrics = data.metrics;

  console.log('\n' + '='.repeat(80));
  console.log('💥 EXTREME Stress Test Results');
  console.log('='.repeat(80));

  console.log(`Total Requests: ${metrics.http_reqs.values.count.toLocaleString()}`);
  console.log(`Successful: ${metrics.successful_requests ? metrics.successful_requests.values.count.toLocaleString() : 0}`);
  console.log(`Rate Limited (429): ${metrics.rate_limited_requests ? metrics.rate_limited_requests.values.count.toLocaleString() : 0}`);
  console.log(`Failed: ${metrics.http_req_failed ? metrics.http_req_failed.values.count.toLocaleString() : 0}`);
  console.log(`Error Rate: ${(metrics.errors.values.rate * 100).toFixed(2)}%`);

  console.log('\nThroughput:');
  console.log(`  Average TPS: ${metrics.http_reqs.values.rate.toFixed(2)} req/s`);
  console.log(`  Target: 800 TPS (3,000명 × 16회/분 - 극한 Burst)`);

  console.log('\nLatency:');
  console.log(`  p50: ${metrics.http_req_duration.values['p(50)'].toFixed(2)}ms`);
  console.log(`  p95: ${metrics.http_req_duration.values['p(95)'].toFixed(2)}ms`);
  console.log(`  p99: ${metrics.http_req_duration.values['p(99)'].toFixed(2)}ms`);
  console.log(`  max: ${metrics.http_req_duration.values.max.toFixed(2)}ms`);

  console.log('\nAuth Performance:');
  if (metrics.auth_overhead_ms) {
    console.log(`  p95: ${metrics.auth_overhead_ms.values['p(95)'].toFixed(2)}ms`);
    console.log(`  max: ${metrics.auth_overhead_ms.values.max.toFixed(2)}ms`);
  }

  console.log('='.repeat(80));

  // Determine if system handled extreme stress
  const errorRatePercent = metrics.errors.values.rate * 100;
  const p95Latency = metrics.http_req_duration.values['p(95)'];
  const actualTPS = metrics.http_reqs.values.rate;

  if (actualTPS >= 800 && errorRatePercent < 5 && p95Latency < 5000) {
    console.log('✅ System handled EXTREME stress (all burst) excellently!');
    console.log(`   ${actualTPS.toFixed(0)} TPS with <5% errors`);
  } else if (actualTPS >= 700 && errorRatePercent < 10) {
    console.log('⚠️  System degraded under extreme stress but stayed operational');
    console.log(`   ${actualTPS.toFixed(0)} TPS, ${errorRatePercent.toFixed(2)}% errors`);
  } else {
    console.log('❌ System struggled under extreme stress');
    console.log(`   ${actualTPS.toFixed(0)} TPS, ${errorRatePercent.toFixed(2)}% errors`);
  }

  console.log('='.repeat(80) + '\n');

  return {
    'stdout': JSON.stringify(data, null, 2),
    '../results/stress-test-summary.json': JSON.stringify({
      timestamp: new Date().toISOString(),
      total_requests: metrics.http_reqs.values.count,
      successful: metrics.successful_requests ? metrics.successful_requests.values.count : 0,
      rate_limited: metrics.rate_limited_requests ? metrics.rate_limited_requests.values.count : 0,
      error_rate_percent: errorRatePercent,
      p95_latency_ms: p95Latency,
      max_latency_ms: metrics.http_req_duration.values.max,
      requests_per_second: metrics.http_reqs.values.rate,
    }, null, 2),
  };
}
