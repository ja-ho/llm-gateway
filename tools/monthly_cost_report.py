#!/usr/bin/env python3
"""
월간 비용 리포트 자동화

매월 1일에 지난달 Agent별 비용 리포트 생성 및 Slack 전송

Usage:
  # 지난달 리포트 생성 (자동)
  python tools/monthly_cost_report.py

  # 특정 월 리포트 생성
  python tools/monthly_cost_report.py --year 2026 --month 3

Cron 설정:
  0 9 1 * * python /app/tools/monthly_cost_report.py
"""

import os
import sys
import argparse
import asyncio
from datetime import datetime, timedelta
from pathlib import Path
import logging

try:
    import asyncpg
    import requests
except ImportError:
    print("Required packages not installed. Run:")
    print("  pip install asyncpg requests")
    sys.exit(1)

# 로깅 설정
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# 모델별 가격 ($/M tokens)
PRICING = {
    # Anthropic
    "claude-opus-4": {"input": 15.0, "output": 75.0},
    "claude-sonnet-4": {"input": 3.0, "output": 15.0},
    "claude-3-5-sonnet-20241022": {"input": 3.0, "output": 15.0},
    "claude-3-5-haiku-20241022": {"input": 1.0, "output": 5.0},
    "claude-3-haiku-20240307": {"input": 0.25, "output": 1.25},

    # OpenAI
    "gpt-4o": {"input": 5.0, "output": 15.0},
    "gpt-4o-mini": {"input": 0.15, "output": 0.6},
    "gpt-4-turbo": {"input": 10.0, "output": 30.0},

    # DeepSeek
    "deepseek-chat": {"input": 0.14, "output": 0.28},
    "deepseek-coder": {"input": 0.14, "output": 0.28},

    # Internal (무료)
    "llama-3-70b": {"input": 0.0, "output": 0.0},
    "llama-3-8b": {"input": 0.0, "output": 0.0},
}


async def generate_monthly_report(year: int, month: int):
    """
    특정 월의 Agent별 비용 리포트 생성

    Args:
        year: 년도
        month: 월 (1-12)
    """
    logger.info(f"Generating monthly report for {year}-{month:02d}")

    # PostgreSQL 연결
    conn = await asyncpg.connect(
        host=os.getenv("POSTGRES_HOST", "postgres"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        database=os.getenv("POSTGRES_DB", "llm_gateway"),
        user=os.getenv("POSTGRES_USER", "postgres"),
        password=os.getenv("POSTGRES_PASSWORD", "postgres")
    )

    try:
        # Agent별 사용량 조회
        query = """
        SELECT
            a.agent_name,
            a.agent_type,
            l.requested_model,
            SUM(l.prompt_tokens) as prompt_tokens,
            SUM(l.completion_tokens) as completion_tokens,
            SUM(l.total_tokens) as total_tokens,
            SUM(CASE WHEN l.is_redirected THEN l.total_tokens ELSE 0 END) as fallback_tokens,
            COUNT(*) as request_count,
            COUNT(CASE WHEN l.is_redirected THEN 1 END) as fallback_count
        FROM token_usage_logs l
        JOIN users u ON l.user_id = u.id
        LEFT JOIN agents a ON u.agent_id = a.id
        WHERE DATE_TRUNC('month', l.created_at) = $1
        GROUP BY a.agent_name, a.agent_type, l.requested_model
        ORDER BY total_tokens DESC
        """

        start_date = datetime(year, month, 1)
        rows = await conn.fetch(query, start_date)

        if not rows:
            logger.warning(f"No data found for {year}-{month:02d}")
            await conn.close()
            return

        # 데이터 처리
        report_data = []
        total_cost = 0.0
        total_requests = 0
        total_tokens = 0
        total_fallback_tokens = 0

        for row in rows:
            agent_name = row["agent_name"] or "Unknown"
            agent_type = row["agent_type"] or "unknown"
            model = row["requested_model"]
            prompt_tokens = row["prompt_tokens"] or 0
            completion_tokens = row["completion_tokens"] or 0
            total_tokens_row = row["total_tokens"] or 0
            fallback_tokens = row["fallback_tokens"] or 0
            request_count = row["request_count"] or 0
            fallback_count = row["fallback_count"] or 0

            # 비용 계산
            pricing = PRICING.get(model, {"input": 0, "output": 0})
            input_cost = (prompt_tokens / 1_000_000) * pricing["input"]
            output_cost = (completion_tokens / 1_000_000) * pricing["output"]
            estimated_cost = input_cost + output_cost

            # Fallback 비율
            fallback_rate = (fallback_count / request_count * 100) if request_count > 0 else 0

            report_data.append({
                "agent_name": agent_name,
                "agent_type": agent_type,
                "model": model,
                "requests": request_count,
                "total_tokens": total_tokens_row,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "fallback_tokens": fallback_tokens,
                "fallback_rate": fallback_rate,
                "estimated_cost": estimated_cost
            })

            total_cost += estimated_cost
            total_requests += request_count
            total_tokens += total_tokens_row
            total_fallback_tokens += fallback_tokens

        # 리포트 생성
        report_content = generate_report_markdown(
            year, month, report_data,
            total_requests, total_tokens, total_fallback_tokens, total_cost
        )

        # 파일 저장
        reports_dir = Path("reports")
        reports_dir.mkdir(exist_ok=True)
        filename = reports_dir / f"cost_report_{year}{month:02d}.md"

        with open(filename, "w", encoding="utf-8") as f:
            f.write(report_content)

        logger.info(f"✅ Report generated: {filename}")

        # Slack 전송 (선택)
        send_slack_report(year, month, report_data, total_cost, total_requests, total_tokens)

    finally:
        await conn.close()


def generate_report_markdown(
    year: int, month: int, data: list,
    total_requests: int, total_tokens: int, total_fallback_tokens: int, total_cost: float
) -> str:
    """
    Markdown 형식의 리포트 생성

    Args:
        year: 년도
        month: 월
        data: Agent별 데이터 리스트
        total_requests: 전체 요청 수
        total_tokens: 전체 토큰 수
        total_fallback_tokens: Fallback 토큰 수
        total_cost: 총 비용

    Returns:
        Markdown 형식의 리포트 문자열
    """
    report = f"""# LLM Gateway 월간 비용 리포트

**기간**: {year}년 {month}월
**생성일**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

---

## 📊 전체 요약

| 항목 | 값 |
|------|------|
| **총 요청 수** | {total_requests:,} |
| **총 토큰 수** | {total_tokens:,} |
| **Fallback 토큰 수** | {total_fallback_tokens:,} |
| **Fallback 비율** | {(total_fallback_tokens / total_tokens * 100) if total_tokens > 0 else 0:.2f}% |
| **총 예상 비용** | **${total_cost:,.2f}** |

---

## 🤖 Agent별 상세

| Agent | Type | Model | Requests | Total Tokens | Prompt | Completion | Fallback | Fallback % | Cost ($) |
|-------|------|-------|----------|--------------|--------|------------|----------|------------|----------|
"""

    for item in data:
        report += (
            f"| {item['agent_name']} "
            f"| {item['agent_type']} "
            f"| {item['model']} "
            f"| {item['requests']:,} "
            f"| {item['total_tokens']:,} "
            f"| {item['prompt_tokens']:,} "
            f"| {item['completion_tokens']:,} "
            f"| {item['fallback_tokens']:,} "
            f"| {item['fallback_rate']:.1f}% "
            f"| ${item['estimated_cost']:.2f} |\n"
        )

    # Agent별 비용 집계
    report += "\n---\n\n## 💰 Agent별 비용 집계\n\n"

    agent_costs = {}
    for item in data:
        agent_name = item['agent_name']
        if agent_name not in agent_costs:
            agent_costs[agent_name] = {
                'cost': 0.0,
                'requests': 0,
                'tokens': 0
            }
        agent_costs[agent_name]['cost'] += item['estimated_cost']
        agent_costs[agent_name]['requests'] += item['requests']
        agent_costs[agent_name]['tokens'] += item['total_tokens']

    # 비용 순으로 정렬
    sorted_agents = sorted(agent_costs.items(), key=lambda x: x[1]['cost'], reverse=True)

    report += "| Agent | Total Cost | Requests | Tokens |\n"
    report += "|-------|------------|----------|--------|\n"
    for agent_name, stats in sorted_agents:
        report += (
            f"| {agent_name} "
            f"| ${stats['cost']:.2f} "
            f"| {stats['requests']:,} "
            f"| {stats['tokens']:,} |\n"
        )

    # 비용 절감 분석
    report += "\n---\n\n## 📉 비용 절감 효과\n\n"

    total_external_tokens = sum(
        item['total_tokens'] - item['fallback_tokens']
        for item in data
        if item['agent_type'] == 'external_model_agent'
    )
    total_internal_fallback = sum(
        item['fallback_tokens']
        for item in data
        if item['agent_type'] == 'internal_model_agent'
    )

    # Internal Agent의 평균 비용 (만약 External 모델 사용 시)
    avg_external_cost_per_million = sum(
        PRICING.get(item['model'], {"input": 0})["input"]
        for item in data
        if item['agent_type'] == 'external_model_agent'
    ) / max(len([d for d in data if d['agent_type'] == 'external_model_agent']), 1)

    saved_cost = (total_internal_fallback / 1_000_000) * avg_external_cost_per_million

    report += f"""
- **Internal Model 사용 토큰**: {total_internal_fallback:,}
- **만약 External Model 사용 시 예상 비용**: ${saved_cost:.2f}
- **절감 효과**: ${saved_cost:.2f} (100%)

---

## 📝 권장 사항

"""

    # 권장 사항 생성
    high_cost_agents = [
        agent for agent, stats in sorted_agents
        if stats['cost'] > (total_cost * 0.3)  # 전체 비용의 30% 이상
    ]

    if high_cost_agents:
        report += "### 🔴 고비용 Agent 최적화\n\n"
        for agent in high_cost_agents:
            report += f"- **{agent}**: 전체 비용의 상당 부분을 차지합니다. Fallback 정책 검토 권장\n"
        report += "\n"

    high_fallback_agents = [
        item['agent_name'] for item in data
        if item['fallback_rate'] > 50 and item['agent_type'] == 'internal_model_agent'
    ]

    if high_fallback_agents:
        report += "### ⚠️ 높은 Fallback 비율 Agent\n\n"
        for agent in set(high_fallback_agents):
            report += f"- **{agent}**: Fallback 비율이 높습니다. 사용 패턴 검토 필요\n"
        report += "\n"

    report += """
---

**생성**: LLM Gateway 자동 리포트 시스템
**문의**: Platform Engineering Team
"""

    return report


def send_slack_report(
    year: int, month: int, data: list,
    total_cost: float, total_requests: int, total_tokens: int
):
    """
    Slack으로 요약 리포트 전송

    Args:
        year: 년도
        month: 월
        data: Agent별 데이터
        total_cost: 총 비용
        total_requests: 전체 요청 수
        total_tokens: 전체 토큰 수
    """
    webhook_url = os.getenv("SLACK_WEBHOOK_URL")

    if not webhook_url:
        logger.warning("SLACK_WEBHOOK_URL not set, skipping Slack notification")
        return

    # Top 5 비용 Agent
    agent_costs = {}
    for item in data:
        agent_name = item['agent_name']
        if agent_name not in agent_costs:
            agent_costs[agent_name] = 0.0
        agent_costs[agent_name] += item['estimated_cost']

    top_agents = sorted(agent_costs.items(), key=lambda x: x[1], reverse=True)[:5]

    top_agents_text = "\n".join([
        f"• *{agent}*: ${cost:.2f}"
        for agent, cost in top_agents
    ])

    # Slack 메시지 구성
    message = {
        "text": f"📊 *LLM Gateway 월간 리포트 - {year}년 {month}월*",
        "attachments": [
            {
                "color": "good",
                "fields": [
                    {
                        "title": "총 예상 비용",
                        "value": f"*${total_cost:,.2f}*",
                        "short": True
                    },
                    {
                        "title": "총 요청 수",
                        "value": f"{total_requests:,}",
                        "short": True
                    },
                    {
                        "title": "총 토큰 수",
                        "value": f"{total_tokens:,}",
                        "short": True
                    }
                ]
            },
            {
                "color": "#808080",
                "title": "Top 5 비용 Agent",
                "text": top_agents_text
            }
        ]
    }

    try:
        logger.info(f"Sending Slack report to {webhook_url[:50]}...")
        resp = requests.post(webhook_url, json=message, timeout=10)
        resp.raise_for_status()
        logger.info("✅ Slack report sent successfully")
    except requests.exceptions.RequestException as e:
        logger.error(f"Failed to send Slack report: {e}")


def main():
    """메인 함수"""
    parser = argparse.ArgumentParser(description="월간 비용 리포트 생성")
    parser.add_argument("--year", type=int, help="년도 (기본: 지난달)")
    parser.add_argument("--month", type=int, help="월 (1-12, 기본: 지난달)")
    args = parser.parse_args()

    # 기본값: 지난달
    if args.year and args.month:
        year = args.year
        month = args.month
    else:
        now = datetime.now()
        last_month = now.replace(day=1) - timedelta(days=1)
        year = last_month.year
        month = last_month.month

    # 유효성 검증
    if not (1 <= month <= 12):
        logger.error(f"Invalid month: {month} (must be 1-12)")
        sys.exit(1)

    logger.info("=== Monthly Cost Report Generator Started ===")
    asyncio.run(generate_monthly_report(year, month))
    logger.info("=== Monthly Cost Report Generator Finished ===")


if __name__ == "__main__":
    main()
