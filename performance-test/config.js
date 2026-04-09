/**
 * Performance Test Configuration
 *
 * Environment-specific targets and test parameters
 *
 * PROJECT GOALS (2 Perspectives):
 *
 * 1. OPERATIONAL PERFORMANCE (운영 예상 성능)
 *    - Peak concurrent users: 3,000명 (30% of DAU)
 *    - Normal load: 350-400 TPS
 *    - Peak load: 500-700 TPS
 *    - Purpose: 실제 운영 환경 검증
 *
 * 2. EXTREME STRESS (극한 스트레스)
 *    - Total user base: 10,000명
 *    - Burst peak: 800 TPS (Auto-scaling target)
 *    - System limit: 1,000+ TPS
 *    - Purpose: 시스템 한계, 복구 능력 검증
 */

// Target environments
export const TARGETS = {
  // Local production-style (docker-compose.yml)
  local: {
    name: 'Local Production',
    auth_url: 'http://localhost:8000',
    gateway_url: 'http://localhost:4000',
  },

  // Local development (docker-compose.dev.yml)
  dev: {
    name: 'Local Development',
    auth_url: 'http://localhost:8001',
    gateway_url: 'http://localhost:4001',
  },

  // Staging environment
  staging: {
    name: 'Staging Environment',
    auth_url: 'http://staging-auth:8000',
    gateway_url: 'http://staging-gateway:4000',
  },

  // Production
  production: {
    name: 'Production',
    auth_url: 'https://auth.example.com',
    gateway_url: 'https://api.example.com',
  },
};

// Get current target from environment variable
const ENV = __ENV.TARGET_ENV || 'local';
export const TARGET = TARGETS[ENV];

// Performance goals (from project requirements)
export const GOALS = {
  // === User Capacity ===
  dau: 10000,                       // Daily Active Users
  peak_active_ratio: 0.30,          // 30% active during peak hours
  peak_concurrent_users: 3000,      // 10,000 × 30%
  total_user_base: 10000,           // Total registered users

  // === Operational Performance (운영 예상) ===
  // 현실적인 피크: 사용자 상태 비율 반영
  // 10% Idle (2회/분) + 40% Normal (8회/분) + 40% Active (12회/분) + 10% Burst (16회/분)
  // = (300×2 + 1200×8 + 1200×12 + 300×16) / 60 = 29,400 / 60 = 490 TPS
  operational: {
    peak_tps: 350,                  // 현실적 피크 (사용자 상태 혼합)
  },

  // === Extreme Stress (극한 스트레스) ===
  // 가중치 계산: 모든 사용자가 Burst 상태
  extreme: {
    burst_tps: 800,                 // 3,000명 × 16회/분 / 60 = 800 TPS
    max_tps: 1667,                  // Theoretical max (10,000명 × 10회/분)
  },

  // === Latency targets ===
  auth_overhead_ms: 10,             // JWT auth < 10ms
  api_latency_p95_ms: 2000,         // p95 latency < 2s (including LLM)
  api_latency_p99_ms: 5000,         // p99 latency < 5s

  // === Error tolerance ===
  error_rate_percent: 0.1,          // < 0.1% error rate (operational)
  error_rate_percent_stress: 5,    // < 5% error rate (stress test)

  // === Stability ===
  soak_duration_hours: 24,          // 24-hour soak test
  soak_users: 2400,                 // 400 TPS for stability
};

// Workload patterns (Coding Agent specific)
export const WORKLOAD = {
  // Request distribution
  chat_percent: 85,                 // 85% chat completion
  streaming_percent: 10,            // 10% streaming requests
  auth_percent: 5,                  // 5% auth (token refresh, new devices)

  // Coding Agent: API calls per minute (Agentic Loop)
  // User action "Fix this bug" → multiple LLM calls
  calls_per_minute: {
    idle: 2,                        // 유휴/검토 중 (문서 읽기, 회의)
    normal: 8,                      // 일반 개발
    active: 12,                     // 활발한 코딩
    burst: 16,                      // 초집중 (디버깅, 리팩토링)
  },

  // Think time = 60 / calls_per_minute
  // Weighted average: 9.8 calls/min ≈ 6초 think time
  think_time_min: 3,                // 16 calls/min (Burst) → 3.75초
  think_time_max: 30,               // 2 calls/min (Idle) → 30초
  think_time_avg: 6,                // 평균 ~9.8 calls/min → 6초

  // Average request duration
  avg_request_duration_sec: 15,     // LLM response time (streaming)
};

// Calculate TPS from active users and calls per minute
export function calculateTPS(activeUsers, callsPerMinute) {
  // TPS = Active Users × (Calls per Minute / 60 seconds)
  return Math.ceil(activeUsers * (callsPerMinute / 60));
}

// Calculate required users for target TPS
export function calculateRequiredUsers(targetTPS, callsPerMinute = 10) {
  // Users = TPS × 60 / Calls per Minute
  return Math.ceil(targetTPS * 60 / callsPerMinute);
}

// Scenario configurations
export const SCENARIOS = {
  smoke: {
    name: 'Smoke Test',
    category: 'validation',
    duration: '1m',
    users: 10,
    calls_per_minute: 10,
    expected_tps: calculateTPS(10, 10),  // ~2 TPS
    description: 'Quick sanity check (CI/CD)',
  },

  scenario: {
    name: 'Scenario Test - Operational Peak',
    category: 'operational',
    duration: '10m',
    users: 3000,                          // Peak concurrent users
    calls_per_minute_avg: 9.8,            // Weighted average
    expected_tps: 350,                    // 현실적 피크 (사용자 상태 혼합)
    description: '운영 피크 부하 검증 (현실적)',
  },

  stress: {
    name: 'Stress Test - Extreme Limit',
    category: 'extreme',
    duration: '15m',
    users: 3000,                          // Same users, all Burst
    calls_per_minute: 16,                 // All users in Burst mode
    expected_tps: 800,                    // 3,000 × 16/60 = 800 TPS
    max_users: 10000,                     // Can test up to total base
    max_tps: 1667,                        // 10,000 × 10/60
    description: '극한 스트레스 - 모든 사용자 Burst 상태',
  },

  soak: {
    name: 'Soak Test - 24h Stability',
    category: 'operational',
    duration: '24h',
    users: 3000,                          // Peak와 동일
    calls_per_minute_avg: 9.8,            // Weighted average
    expected_tps: 350,                    // 피크와 동일 부하 유지
    description: '24시간 안정성 - 피크 부하 지속',
  },
};

// Thresholds for pass/fail
export const THRESHOLDS = {
  // Operational tests (strict)
  operational: {
    'http_req_duration': [`p(95)<${GOALS.api_latency_p95_ms}`],
    'http_req_duration{name:auth}': [`p(95)<50`],
    'http_req_failed': [`rate<${GOALS.error_rate_percent / 100}`],
    'auth_overhead_ms': [`p(95)<${GOALS.auth_overhead_ms}`],
  },

  // Stress tests (relaxed)
  stress: {
    'http_req_duration': [`p(95)<5000`],           // Allow slower under stress
    'http_req_failed': [`rate<${GOALS.error_rate_percent_stress / 100}`],
    'auth_overhead_ms': [`p(95)<50`],              // Auth should still be fast
  },
};

// Test data
export const TEST_MODELS = [
  'claude-sonnet-4',
  'claude-3-5-sonnet-20241022',
  'claude-3-haiku-20240307',
  'gpt-4',
  'gpt-3.5-turbo',
];

export const TEST_PROMPTS = [
  'Review this code and suggest improvements',
  'Explain this error message and how to fix it',
  'Write a function that implements this algorithm',
  'Debug this code snippet',
  'What are best practices for this pattern?',
  'Help me optimize this query',
  'Refactor this code to be more maintainable',
  'Write tests for this function',
];

// Display configuration summary
export function displayConfig() {
  console.log('='.repeat(80));
  console.log('📊 Performance Test Configuration');
  console.log('='.repeat(80));
  console.log(`Environment: ${TARGET.name}`);
  console.log(`Auth URL:    ${TARGET.auth_url}`);
  console.log(`Gateway URL: ${TARGET.gateway_url}`);
  console.log('');
  console.log('🎯 Performance Goals:');
  console.log('');
  console.log('  1️⃣  OPERATIONAL (운영 예상):');
  console.log(`     Peak Concurrent Users: ${GOALS.peak_concurrent_users.toLocaleString()}명 (30% of DAU)`);
  console.log(`     Normal Load:  ${GOALS.operational.normal_tps} TPS (분당 7회 호출)`);
  console.log(`     Peak Load:    ${GOALS.operational.peak_tps} TPS (분당 10회 호출)`);
  console.log(`     Max Load:     ${GOALS.operational.max_tps} TPS (분당 14회 호출)`);
  console.log('');
  console.log('  2️⃣  EXTREME STRESS (극한 스트레스):');
  console.log(`     Total User Base:      ${GOALS.total_user_base.toLocaleString()}명`);
  console.log(`     Burst Peak:   ${GOALS.extreme.burst_tps} TPS (Auto-scaling 목표)`);
  console.log(`     Stress Test:  ${GOALS.extreme.stress_tps}+ TPS (시스템 한계)`);
  console.log(`     Theoretical:  ${GOALS.extreme.max_tps} TPS (10,000명 전원 활성)`);
  console.log('');
  console.log('⚙️  Coding Agent Characteristics:');
  console.log(`     Calls/Min (Idle):   ${WORKLOAD.calls_per_minute.idle}회`);
  console.log(`     Calls/Min (Normal): ${WORKLOAD.calls_per_minute.normal}회`);
  console.log(`     Calls/Min (Active): ${WORKLOAD.calls_per_minute.active}회`);
  console.log(`     Calls/Min (Burst):  ${WORKLOAD.calls_per_minute.burst}회`);
  console.log(`     Think Time:         ${WORKLOAD.think_time_min}-${WORKLOAD.think_time_max}s (avg ${WORKLOAD.think_time_avg}s)`);
  console.log('');
  console.log('📋 Workload Pattern:');
  console.log(`     Chat:      ${WORKLOAD.chat_percent}%`);
  console.log(`     Streaming: ${WORKLOAD.streaming_percent}%`);
  console.log(`     Auth:      ${WORKLOAD.auth_percent}%`);
  console.log('='.repeat(80));
}
