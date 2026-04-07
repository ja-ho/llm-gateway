#!/usr/bin/env python3
"""
Fallback Monitor - Slack 알림 연동

Internal Agent의 Fallback 비율이 50% 초과 시 Slack 알림 전송

Usage:
  python tools/fallback_monitor.py

Cron 설정:
  */10 * * * * python /app/tools/fallback_monitor.py
"""

import os
import sys
import requests
from datetime import datetime, timedelta
import logging

# 로깅 설정
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def check_fallback_rate():
    """
    Elasticsearch에서 최근 10분간 Internal Agent의 Fallback 비율 확인
    50% 초과 시 Slack 알림 전송
    """
    es_url = os.getenv("ELASTICSEARCH_URL", "http://elasticsearch:9200")
    index_pattern = os.getenv("ELASTICSEARCH_INDEX", "litellm-logs")

    # Elasticsearch 쿼리
    search_url = f"{es_url}/{index_pattern}-*/_search"
    query = {
        "query": {
            "bool": {
                "must": [
                    {
                        "range": {
                            "@timestamp": {
                                "gte": "now-10m"
                            }
                        }
                    },
                    {
                        "term": {
                            "metadata.agent_type.keyword": "internal_model_agent"
                        }
                    }
                ]
            }
        },
        "aggs": {
            "total": {
                "value_count": {
                    "field": "_id"
                }
            },
            "fallback_count": {
                "filter": {
                    "term": {
                        "metadata.fallback_applied": True
                    }
                }
            },
            "by_agent": {
                "terms": {
                    "field": "metadata.agent_name.keyword",
                    "size": 10
                },
                "aggs": {
                    "fallback_count": {
                        "filter": {
                            "term": {
                                "metadata.fallback_applied": True
                            }
                        }
                    }
                }
            }
        },
        "size": 0
    }

    try:
        logger.info(f"Querying Elasticsearch: {search_url}")
        resp = requests.post(search_url, json=query, timeout=10)
        resp.raise_for_status()
        data = resp.json()

        # 전체 통계
        total = data["aggregations"]["total"]["value"]
        fallback = data["aggregations"]["fallback_count"]["doc_count"]

        logger.info(f"Total requests: {total}, Fallback requests: {fallback}")

        if total == 0:
            logger.info("No requests in the last 10 minutes")
            return

        rate = (fallback / total) * 100

        # Agent별 상세 정보
        agent_details = []
        for bucket in data["aggregations"]["by_agent"]["buckets"]:
            agent_name = bucket["key"]
            agent_total = bucket["doc_count"]
            agent_fallback = bucket["fallback_count"]["doc_count"]
            agent_rate = (agent_fallback / agent_total * 100) if agent_total > 0 else 0
            agent_details.append({
                "name": agent_name,
                "total": agent_total,
                "fallback": agent_fallback,
                "rate": agent_rate
            })

        # 50% 초과 시 알림
        if rate > 50:
            logger.warning(f"⚠️ High fallback rate detected: {rate:.1f}%")
            send_slack_alert(rate, total, fallback, agent_details)
        else:
            logger.info(f"✅ Fallback rate normal: {rate:.1f}%")

    except requests.exceptions.RequestException as e:
        logger.error(f"Failed to query Elasticsearch: {e}")
    except KeyError as e:
        logger.error(f"Unexpected response format from Elasticsearch: {e}")
    except Exception as e:
        logger.error(f"Unexpected error: {e}")


def send_slack_alert(rate: float, total: int, fallback: int, agent_details: list):
    """
    Slack Webhook으로 알림 전송

    Args:
        rate: Fallback 비율 (%)
        total: 전체 요청 수
        fallback: Fallback 요청 수
        agent_details: Agent별 상세 정보
    """
    webhook_url = os.getenv("SLACK_WEBHOOK_URL")

    if not webhook_url:
        logger.warning("SLACK_WEBHOOK_URL not set, skipping notification")
        return

    # Agent별 상세 정보 포맷팅
    agent_fields = []
    for agent in agent_details:
        if agent["fallback"] > 0:  # Fallback이 있는 Agent만 표시
            agent_fields.append({
                "title": agent["name"],
                "value": f"{agent['rate']:.1f}% ({agent['fallback']}/{agent['total']})",
                "short": True
            })

    # Slack 메시지 구성
    message = {
        "text": "⚠️ *Internal Agent Fallback Alert*",
        "attachments": [
            {
                "color": "warning" if rate < 75 else "danger",
                "fields": [
                    {
                        "title": "Overall Fallback Rate",
                        "value": f"*{rate:.1f}%*",
                        "short": True
                    },
                    {
                        "title": "Time Range",
                        "value": "Last 10 minutes",
                        "short": True
                    },
                    {
                        "title": "Total Requests",
                        "value": f"{total:,}",
                        "short": True
                    },
                    {
                        "title": "Fallback Requests",
                        "value": f"{fallback:,}",
                        "short": True
                    }
                ]
            }
        ]
    }

    # Agent별 상세 정보 추가
    if agent_fields:
        message["attachments"].append({
            "color": "#808080",
            "title": "Agent Details",
            "fields": agent_fields
        })

    try:
        logger.info(f"Sending Slack notification to {webhook_url[:50]}...")
        resp = requests.post(webhook_url, json=message, timeout=10)
        resp.raise_for_status()
        logger.info("✅ Slack notification sent successfully")
    except requests.exceptions.RequestException as e:
        logger.error(f"Failed to send Slack notification: {e}")


if __name__ == "__main__":
    logger.info("=== Fallback Monitor Started ===")
    check_fallback_rate()
    logger.info("=== Fallback Monitor Finished ===")
