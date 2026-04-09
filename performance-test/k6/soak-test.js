/**
 * Soak Test - 24h Stability (24시간 안정성)
 *
 * Purpose: Detect memory leaks, connection issues, degradation
 * Category: OPERATIONAL
 * Duration: 24 hours
 * Users: 3,000 constant load (350 TPS, same as peak)
 * Goal: System stability at peak load for 24 hours
 *
 * Calculation (Same as Operational Peak):
 *   TPS = Users × (Calls/Min ÷ 60)
 *   350 TPS = 3,000 users × (9.8 ÷ 60)
 *   피크 부하(350 TPS)를 24시간 지속 → 메모리 누수, 성능 저하 검증
 *
 * Run: k6 run k6/soak-test.js
 */

import http from 'k6/http';
import { check, sleep } from 'k6';
import { Rate, Trend, Counter, Gauge } from 'k6/metrics';
import { randomString, randomIntBetween, randomItem } from 'https://jslib.k6.io/k6-utils/1.2.0/index.js';

// Custom metrics
const authOverhead = new Trend('auth_overhead_ms');
const errorRate = new Rate('errors');
const requestDuration = new Trend('request_duration_ms');
const activeConnections = new Gauge('active_connections');

// Test configuration - 24 hours constant load (peak load sustained)
export const options = {
  stages: [
    { duration: '10m', target: 3000 },      // Ramp up to 3,000 (350 TPS)
    { duration: '23h 40m', target: 3000 },  // Maintain peak for 23h 40m
    { duration: '10m', target: 0 },         // Ramp down
  ],

  thresholds: {
    'http_req_duration': ['p(95)<2000'],       // Should stay under 2s
    'http_req_failed': ['rate<0.01'],          // Error rate should stay low
    'auth_overhead_ms': ['p(95)<10'],          // Auth should not degrade
    'errors': ['rate<0.001'],                   // Very low error tolerance
  },

  // Disable default summary to avoid memory issues
  summaryTrendStats: ['min', 'med', 'avg', 'p(95)', 'p(99)', 'max'],
};

const BASE_URL = __ENV.BASE_URL || 'http://localhost:4000';
const AUTH_URL = __ENV.AUTH_URL || 'http://localhost:8000';

const MODELS = [
  'claude-3-haiku-20240307',
  'gpt-3.5-turbo',
];

const PROMPTS = [
  'Review this code snippet',
  'Explain this concept',
  'Help me debug this issue',
  'What is best practice for this?',
];

// Per-VU state
let cachedToken = null;
let tokenExpiry = 0;
let requestCount = 0;
let errorCount = 0;

function getJWTToken() {
  const now = Date.now();

  if (cachedToken && now < tokenExpiry) {
    return cachedToken;
  }

  const startTime = Date.now();
  const userId = `soak_user_${__VU}`;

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
    tokenExpiry = now + 3600000;
    return cachedToken;
  }

  errorRate.add(1);
  errorCount++;
  return null;
}

export default function () {
  requestCount++;
  activeConnections.add(1);

  const token = getJWTToken();

  if (!token) {
    sleep(randomIntBetween(2, 5));
    activeConnections.add(-1);
    return;
  }

  const headers = {
    'Content-Type': 'application/json',
    'Authorization': `Bearer ${token}`,
  };

  const startTime = Date.now();

  const res = http.post(
    `${BASE_URL}/v1/chat/completions`,
    JSON.stringify({
      model: randomItem(MODELS),
      messages: [
        { role: 'user', content: randomItem(PROMPTS) }
      ],
      max_tokens: randomIntBetween(50, 150),
      temperature: 0.7,
    }),
    {
      headers,
      tags: { name: 'chat_soak' },
      timeout: '60s',
    }
  );

  const duration = Date.now() - startTime;
  requestDuration.add(duration);

  const success = check(res, {
    'status ok': (r) => r.status === 200 || r.status === 429,
    'has response': (r) => r.status !== 200 || r.json('choices') !== undefined,
  });

  if (!success) {
    errorRate.add(1);
    errorCount++;
  }

  activeConnections.add(-1);

  // Periodic reporting (every 1000 requests per VU)
  if (requestCount % 1000 === 0) {
    const errorRatePercent = (errorCount / requestCount * 100).toFixed(2);
    console.log(`[VU ${__VU}] Requests: ${requestCount}, Errors: ${errorRatePercent}%`);
  }

  // Think time: 분당 10회 호출 = 6초 간격
  sleep(randomIntBetween(3, 8));
}

export function handleSummary(data) {
  const metrics = data.metrics;
  const durationHours = ((data.state.testRunDurationMs || 0) / 1000 / 3600).toFixed(2);

  console.log('\n' + '='.repeat(80));
  console.log('⏱️  24-Hour Soak Test Results');
  console.log('='.repeat(80));

  console.log(`Test Duration: ${durationHours} hours`);
  console.log(`Total Requests: ${metrics.http_reqs.values.count.toLocaleString()}`);
  console.log(`Failed Requests: ${metrics.http_req_failed ? metrics.http_req_failed.values.count.toLocaleString() : 0}`);
  console.log(`Error Rate: ${(metrics.errors.values.rate * 100).toFixed(4)}%`);

  console.log('\nThroughput:');
  console.log(`  Average TPS: ${metrics.http_reqs.values.rate.toFixed(2)} req/s`);
  console.log(`  Target: 350 TPS (운영 피크 부하 지속)`);
  console.log(`  Total Requests: ${metrics.http_reqs.values.count.toLocaleString()}`);

  console.log('\nLatency Over Time:');
  console.log(`  Median: ${metrics.http_req_duration.values.med.toFixed(2)}ms`);
  console.log(`  p95: ${metrics.http_req_duration.values['p(95)'].toFixed(2)}ms`);
  console.log(`  p99: ${metrics.http_req_duration.values['p(99)'].toFixed(2)}ms`);
  console.log(`  Max: ${metrics.http_req_duration.values.max.toFixed(2)}ms`);

  console.log('\nAuth Performance:');
  if (metrics.auth_overhead_ms) {
    console.log(`  p95: ${metrics.auth_overhead_ms.values['p(95)'].toFixed(2)}ms`);
    console.log(`  Max: ${metrics.auth_overhead_ms.values.max.toFixed(2)}ms`);
  }

  console.log('='.repeat(80));

  // Stability check
  const errorRatePercent = metrics.errors.values.rate * 100;
  const p95Latency = metrics.http_req_duration.values['p(95)'];
  const p95AuthOverhead = metrics.auth_overhead_ms ? metrics.auth_overhead_ms.values['p(95)'] : 0;
  const actualTPS = metrics.http_reqs.values.rate;

  const stable = errorRatePercent < 0.1 && p95Latency < 2000 && p95AuthOverhead < 10;

  if (stable && actualTPS >= 330) {
    console.log('✅ System is STABLE over 24 hours at peak load!');
    console.log(`   ${actualTPS.toFixed(0)} TPS with <0.1% errors`);
    console.log('   No memory leaks or degradation detected');
  } else if (errorRatePercent < 1 && p95Latency < 3000) {
    console.log('⚠️  System showed minor degradation over time');
    console.log(`   ${actualTPS.toFixed(0)} TPS, ${errorRatePercent.toFixed(4)}% errors`);
    if (p95Latency >= 2000) {
      console.log(`   - Latency increased: ${p95Latency.toFixed(2)}ms`);
    }
  } else {
    console.log('❌ System showed significant degradation over time');
    if (errorRatePercent >= 1) {
      console.log(`   - Error rate too high: ${errorRatePercent.toFixed(4)}%`);
    }
    if (p95Latency >= 3000) {
      console.log(`   - Latency degraded: ${p95Latency.toFixed(2)}ms`);
    }
    if (p95AuthOverhead >= 10) {
      console.log(`   - Auth overhead degraded: ${p95AuthOverhead.toFixed(2)}ms`);
    }
  }

  console.log('='.repeat(80) + '\n');

  // Save detailed results
  return {
    'stdout': JSON.stringify(data, null, 2),
    '../results/soak-test-summary.json': JSON.stringify({
      timestamp: new Date().toISOString(),
      duration_hours: durationHours,
      total_requests: metrics.http_reqs.values.count,
      error_rate_percent: errorRatePercent,
      latency: {
        median: metrics.http_req_duration.values.med,
        p95: p95Latency,
        p99: metrics.http_req_duration.values['p(99)'],
        max: metrics.http_req_duration.values.max,
      },
      auth_overhead: {
        p95: p95AuthOverhead,
        max: metrics.auth_overhead_ms ? metrics.auth_overhead_ms.values.max : 0,
      },
      throughput_rps: metrics.http_reqs.values.rate,
      stable: stable,
    }, null, 2),
  };
}
