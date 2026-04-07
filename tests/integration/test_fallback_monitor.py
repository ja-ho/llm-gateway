"""
Integration tests for fallback_monitor.py (P1 feature).
"""

import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
import json


@pytest.mark.integration
@pytest.mark.monitoring
class TestFallbackMonitor:
    """Test fallback monitoring and Slack alerts."""

    @pytest.mark.asyncio
    async def test_check_fallback_rate_below_threshold(self, mock_postgres, mock_httpx_client):
        """Test fallback rate below 50% threshold (no alert)."""
        from tools.fallback_monitor import check_fallback_rate

        # Mock PostgreSQL query to return low fallback rate
        async def mock_fetchrow(*args, **kwargs):
            return {
                "total_requests": 1000,
                "fallback_requests": 300,  # 30% fallback rate
                "fallback_rate": 0.30
            }

        mock_postgres.fetchrow = mock_fetchrow

        with patch("tools.fallback_monitor.get_db", return_value=mock_postgres):
            with patch("tools.fallback_monitor.httpx.AsyncClient", return_value=mock_httpx_client):
                result = await check_fallback_rate()

                # Should not send Slack alert
                mock_httpx_client.post.assert_not_called()
                assert result["alert_sent"] is False

    @pytest.mark.asyncio
    async def test_check_fallback_rate_above_threshold(self, mock_postgres, mock_httpx_client):
        """Test fallback rate above 50% threshold (sends alert)."""
        from tools.fallback_monitor import check_fallback_rate

        # Mock PostgreSQL query to return high fallback rate
        async def mock_fetchrow(*args, **kwargs):
            return {
                "total_requests": 1000,
                "fallback_requests": 600,  # 60% fallback rate
                "fallback_rate": 0.60,
                "top_agents": [
                    {"agent_id": "agent-1", "agent_name": "Agent 1", "fallback_count": 300},
                    {"agent_id": "agent-2", "agent_name": "Agent 2", "fallback_count": 200},
                ]
            }

        mock_postgres.fetchrow = mock_fetchrow

        with patch("tools.fallback_monitor.get_db", return_value=mock_postgres):
            with patch("tools.fallback_monitor.httpx.AsyncClient", return_value=mock_httpx_client):
                with patch("tools.fallback_monitor.SLACK_WEBHOOK_URL", "https://hooks.slack.com/test"):
                    result = await check_fallback_rate()

                    # Should send Slack alert
                    mock_httpx_client.post.assert_called_once()
                    assert result["alert_sent"] is True
                    assert result["fallback_rate"] == 0.60

    @pytest.mark.asyncio
    async def test_slack_message_format(self, mock_postgres, mock_httpx_client):
        """Test Slack message format and content."""
        from tools.fallback_monitor import send_slack_alert

        alert_data = {
            "fallback_rate": 0.65,
            "total_requests": 1000,
            "fallback_requests": 650,
            "time_range": "10 minutes",
            "top_agents": [
                {"agent_id": "agent-1", "agent_name": "Agent 1", "fallback_count": 400},
                {"agent_id": "agent-2", "agent_name": "Agent 2", "fallback_count": 250},
            ]
        }

        with patch("tools.fallback_monitor.httpx.AsyncClient", return_value=mock_httpx_client):
            with patch("tools.fallback_monitor.SLACK_WEBHOOK_URL", "https://hooks.slack.com/test"):
                await send_slack_alert(alert_data)

                mock_httpx_client.post.assert_called_once()
                call_args = mock_httpx_client.post.call_args

                # Verify Slack webhook URL
                assert call_args[0][0] == "https://hooks.slack.com/test"

                # Verify message structure
                message = call_args[1]["json"]
                assert "text" in message or "blocks" in message
                assert "65%" in str(message)  # Fallback rate
                assert "Agent 1" in str(message)

    @pytest.mark.asyncio
    async def test_query_time_range(self, mock_postgres):
        """Test query looks at correct time range (last 10 minutes)."""
        from tools.fallback_monitor import check_fallback_rate

        captured_query = None

        async def mock_fetchrow(query, *args, **kwargs):
            nonlocal captured_query
            captured_query = query
            return {"total_requests": 100, "fallback_requests": 10, "fallback_rate": 0.1}

        mock_postgres.fetchrow = mock_fetchrow

        with patch("tools.fallback_monitor.get_db", return_value=mock_postgres):
            await check_fallback_rate()

            # Verify query includes 10-minute time range
            assert captured_query is not None
            assert "INTERVAL '10 minutes'" in captured_query or "10 minute" in captured_query.lower()

    @pytest.mark.asyncio
    async def test_handle_database_error(self, mock_postgres):
        """Test error handling when database query fails."""
        from tools.fallback_monitor import check_fallback_rate

        # Mock database error
        async def mock_fetchrow(*args, **kwargs):
            raise Exception("Database connection failed")

        mock_postgres.fetchrow = mock_fetchrow

        with patch("tools.fallback_monitor.get_db", return_value=mock_postgres):
            result = await check_fallback_rate()

            # Should handle error gracefully
            assert result["success"] is False
            assert "error" in result

    @pytest.mark.asyncio
    async def test_agent_breakdown_in_alert(self, mock_postgres, mock_httpx_client):
        """Test alert includes agent-level breakdown."""
        from tools.fallback_monitor import check_fallback_rate

        async def mock_fetchrow(*args, **kwargs):
            return {
                "total_requests": 1000,
                "fallback_requests": 700,
                "fallback_rate": 0.70
            }

        async def mock_fetch(*args, **kwargs):
            # Top agents by fallback count
            return [
                {"agent_id": "agent-1", "agent_name": "Claude Code", "fallback_count": 400, "fallback_rate": 0.80},
                {"agent_id": "agent-2", "agent_name": "Roo Code", "fallback_count": 200, "fallback_rate": 0.60},
                {"agent_id": "agent-3", "agent_name": "Continue", "fallback_count": 100, "fallback_rate": 0.50},
            ]

        mock_postgres.fetchrow = mock_fetchrow
        mock_postgres.fetch = mock_fetch

        with patch("tools.fallback_monitor.get_db", return_value=mock_postgres):
            with patch("tools.fallback_monitor.httpx.AsyncClient", return_value=mock_httpx_client):
                with patch("tools.fallback_monitor.SLACK_WEBHOOK_URL", "https://hooks.slack.com/test"):
                    result = await check_fallback_rate()

                    assert result["alert_sent"] is True

                    # Verify Slack message includes agent breakdown
                    call_args = mock_httpx_client.post.call_args
                    message = str(call_args[1]["json"])
                    assert "Claude Code" in message
                    assert "Roo Code" in message
                    assert "Continue" in message


@pytest.mark.integration
@pytest.mark.monitoring
@pytest.mark.slow
class TestFallbackMonitorCron:
    """Test fallback monitor cron job scheduling."""

    def test_cron_schedule_every_10_minutes(self):
        """Test cron job runs every 10 minutes."""
        # Read docker-compose.yml or k8s cronjob config
        import yaml

        with open("docker-compose.yml", "r") as f:
            compose = yaml.safe_load(f)

        monitoring_worker = compose["services"]["monitoring-worker"]
        cron_schedule = monitoring_worker.get("environment", {}).get("CRON_SCHEDULE")

        # Verify it's set to run every 10 minutes
        assert cron_schedule == "*/10 * * * *" or "10 minute" in str(monitoring_worker)

    @pytest.mark.asyncio
    async def test_cron_execution_idempotency(self, mock_postgres):
        """Test multiple executions don't cause issues."""
        from tools.fallback_monitor import check_fallback_rate

        async def mock_fetchrow(*args, **kwargs):
            return {"total_requests": 100, "fallback_requests": 10, "fallback_rate": 0.1}

        mock_postgres.fetchrow = mock_fetchrow

        with patch("tools.fallback_monitor.get_db", return_value=mock_postgres):
            # Run multiple times
            result1 = await check_fallback_rate()
            result2 = await check_fallback_rate()
            result3 = await check_fallback_rate()

            # All should succeed
            assert result1["success"] is True
            assert result2["success"] is True
            assert result3["success"] is True


@pytest.mark.integration
@pytest.mark.monitoring
class TestFallbackMonitorMetrics:
    """Test metrics collection for fallback monitoring."""

    @pytest.mark.asyncio
    async def test_calculate_fallback_rate_by_model(self, mock_postgres):
        """Test calculating fallback rate broken down by model."""
        from tools.fallback_monitor import get_fallback_rate_by_model

        async def mock_fetch(*args, **kwargs):
            return [
                {"model": "claude-3-5-sonnet-20241022", "total": 800, "fallbacks": 400, "rate": 0.50},
                {"model": "claude-3-haiku-20240307", "total": 200, "fallbacks": 10, "rate": 0.05},
            ]

        mock_postgres.fetch = mock_fetch

        with patch("tools.fallback_monitor.get_db", return_value=mock_postgres):
            rates = await get_fallback_rate_by_model()

            assert len(rates) == 2
            assert rates[0]["model"] == "claude-3-5-sonnet-20241022"
            assert rates[0]["rate"] == 0.50
            assert rates[1]["rate"] == 0.05

    @pytest.mark.asyncio
    async def test_track_fallback_trend(self, mock_postgres):
        """Test tracking fallback rate over time (trend analysis)."""
        from tools.fallback_monitor import get_fallback_trend

        async def mock_fetch(*args, **kwargs):
            # Historical data: last 6 intervals (1 hour)
            return [
                {"timestamp": datetime.now(timezone.utc) - timedelta(minutes=50), "rate": 0.30},
                {"timestamp": datetime.now(timezone.utc) - timedelta(minutes=40), "rate": 0.35},
                {"timestamp": datetime.now(timezone.utc) - timedelta(minutes=30), "rate": 0.45},
                {"timestamp": datetime.now(timezone.utc) - timedelta(minutes=20), "rate": 0.55},
                {"timestamp": datetime.now(timezone.utc) - timedelta(minutes=10), "rate": 0.60},
                {"timestamp": datetime.now(timezone.utc), "rate": 0.70},
            ]

        mock_postgres.fetch = mock_fetch

        with patch("tools.fallback_monitor.get_db", return_value=mock_postgres):
            trend = await get_fallback_trend()

            assert len(trend) == 6
            # Verify ascending trend
            assert trend[-1]["rate"] > trend[0]["rate"]
