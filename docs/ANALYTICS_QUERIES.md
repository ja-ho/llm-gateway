# LLM Gateway Analytics Queries

ClickHouse 기반 분석 쿼리 모음입니다.

## 📊 통계 쿼리

### 1. 세션 통계

```sql
-- 일별 세션 수 및 평균 세션 시간
SELECT
    date,
    team_name,
    COUNT(DISTINCT session_id) as session_count,
    AVG(session_duration_ms) / 1000 as avg_session_duration_sec,
    SUM(request_count) as total_requests,
    SUM(total_tokens) as total_tokens
FROM llm_gateway.session_events
WHERE action = 'session_end'
  AND date >= today() - 30
GROUP BY date, team_name
ORDER BY date DESC, session_count DESC;
```

### 2. 토큰 사용량 및 비용

```sql
-- 팀별 일별 토큰 사용량 및 비용
SELECT
    date,
    team_name,
    SUM(total_tokens) as total_tokens,
    SUM(estimated_cost) as total_cost,
    COUNT(*) as request_count,
    COUNT(DISTINCT user_id) as active_users
FROM llm_gateway.llm_usage_logs
WHERE date >= today() - 30
GROUP BY date, team_name
ORDER BY date DESC, total_cost DESC;
```

### 3. 코드 수정 통계

```sql
-- 사용자별 코드 수정 라인 수
SELECT
    user_id,
    team_name,
    SUM(lines_added) as total_lines_added,
    SUM(lines_removed) as total_lines_removed,
    SUM(files_changed) as total_files_changed
FROM llm_gateway.code_activity
WHERE event_type = 'code_modification'
  AND date >= today() - 30
GROUP BY user_id, team_name
ORDER BY total_lines_added DESC;
```

### 4. 커밋/PR 통계

```sql
-- 팀별 Git 활동
SELECT
    date,
    team_name,
    countIf(action = 'commit') as commit_count,
    countIf(action = 'pr_created') as pr_created_count,
    COUNT(DISTINCT user_id) as active_developers
FROM llm_gateway.code_activity
WHERE event_type = 'git_activity'
  AND date >= today() - 30
GROUP BY date, team_name
ORDER BY date DESC;
```

## 🔍 감사(Audit) 쿼리

### 5. 도구 허가 결정

```sql
-- 도구 허가 결정 통계
SELECT
    tool_name,
    decision,
    COUNT(*) as decision_count,
    COUNT(DISTINCT user_id) as affected_users
FROM llm_gateway.audit_events
WHERE event_type = 'tool_permission'
  AND date >= today() - 7
GROUP BY tool_name, decision
ORDER BY decision_count DESC;
```

### 6. API 상세 분석

```sql
-- API endpoint별 사용 통계 및 프롬프트 길이
SELECT
    endpoint,
    COUNT(*) as request_count,
    AVG(latency_ms) as avg_latency_ms,
    AVG(prompt_length_chars) as avg_prompt_length,
    AVG(prompt_message_count) as avg_message_count
FROM llm_gateway.audit_events
WHERE event_type = 'api_request'
  AND date >= today() - 7
GROUP BY endpoint
ORDER BY request_count DESC;
```

## 🚀 실시간 모니터링

### 7. 시간별 사용량

```sql
-- 시간별 토큰 사용량 (오늘)
SELECT
    hour,
    team_name,
    SUM(total_tokens) as total_tokens,
    COUNT(*) as request_count
FROM llm_gateway.hourly_usage_mv
WHERE date = today()
GROUP BY hour, team_name
ORDER BY hour DESC;
```

## 배포

ClickHouse 스키마 적용:
```bash
clickhouse-client --queries-file=clickhouse/schema.sql
```
