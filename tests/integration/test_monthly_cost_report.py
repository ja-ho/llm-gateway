"""
Integration tests for monthly_cost_report.py (P1 feature).
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from decimal import Decimal
import json


@pytest.mark.integration
@pytest.mark.monitoring
class TestMonthlyCostReport:
    """Test monthly cost reporting and Slack delivery."""

    @pytest.mark.asyncio
    async def test_generate_monthly_report(self, mock_postgres):
        """Test generating monthly cost report."""
        from tools.monthly_cost_report import generate_monthly_report

        # Mock database query to return usage data
        async def mock_fetch(*args, **kwargs):
            return [
                {
                    "agent_id": "agent-1",
                    "agent_name": "Claude Code",
                    "team_id": "team-1",
                    "team_name": "Engineering",
                    "model": "claude-3-5-sonnet-20241022",
                    "total_requests": 10000,
                    "prompt_tokens": 15000000,
                    "completion_tokens": 5000000,
                    "total_tokens": 20000000,
                    "cost": Decimal("105.00"),  # $3/M prompt + $15/M completion
                },
                {
                    "agent_id": "agent-2",
                    "agent_name": "Roo Code",
                    "team_id": "team-1",
                    "team_name": "Engineering",
                    "model": "claude-3-haiku-20240307",
                    "total_requests": 5000,
                    "prompt_tokens": 2500000,
                    "completion_tokens": 1250000,
                    "total_tokens": 3750000,
                    "cost": Decimal("1.5625"),  # $0.25/M prompt + $1.25/M completion
                },
            ]

        mock_postgres.fetch = mock_fetch

        with patch("tools.monthly_cost_report.get_db", return_value=mock_postgres):
            report = await generate_monthly_report(year=2026, month=4)

            assert report is not None
            assert "total_cost" in report
            assert report["total_cost"] == Decimal("106.5625")
            assert len(report["agents"]) == 2

    @pytest.mark.asyncio
    async def test_report_breakdown_by_agent(self, mock_postgres):
        """Test report includes agent-level breakdown."""
        from tools.monthly_cost_report import generate_monthly_report

        async def mock_fetch(*args, **kwargs):
            return [
                {
                    "agent_id": "agent-1",
                    "agent_name": "Claude Code",
                    "model": "claude-3-5-sonnet-20241022",
                    "cost": Decimal("105.00"),
                    "total_tokens": 20000000,
                },
                {
                    "agent_id": "agent-2",
                    "agent_name": "Roo Code",
                    "model": "claude-3-haiku-20240307",
                    "cost": Decimal("1.56"),
                    "total_tokens": 3750000,
                },
            ]

        mock_postgres.fetch = mock_fetch

        with patch("tools.monthly_cost_report.get_db", return_value=mock_postgres):
            report = await generate_monthly_report(year=2026, month=4)

            # Verify agent breakdown
            assert len(report["agents"]) == 2
            claude_code = next(a for a in report["agents"] if a["agent_name"] == "Claude Code")
            assert claude_code["cost"] == Decimal("105.00")

    @pytest.mark.asyncio
    async def test_report_breakdown_by_team(self, mock_postgres):
        """Test report includes team-level breakdown."""
        from tools.monthly_cost_report import generate_monthly_report

        async def mock_fetch(*args, **kwargs):
            return [
                {"team_id": "team-1", "team_name": "Engineering", "cost": Decimal("500.00")},
                {"team_id": "team-2", "team_name": "Data Science", "cost": Decimal("300.00")},
                {"team_id": "team-3", "team_name": "Product", "cost": Decimal("200.00")},
            ]

        mock_postgres.fetch = mock_fetch

        with patch("tools.monthly_cost_report.get_db", return_value=mock_postgres):
            report = await generate_monthly_report(year=2026, month=4)

            # Verify team breakdown
            assert len(report["teams"]) == 3
            engineering = next(t for t in report["teams"] if t["team_name"] == "Engineering")
            assert engineering["cost"] == Decimal("500.00")

    @pytest.mark.asyncio
    async def test_report_breakdown_by_model(self, mock_postgres):
        """Test report includes model-level cost breakdown."""
        from tools.monthly_cost_report import generate_monthly_report

        async def mock_fetch(*args, **kwargs):
            return [
                {
                    "model": "claude-3-5-sonnet-20241022",
                    "total_requests": 15000,
                    "total_tokens": 30000000,
                    "cost": Decimal("750.00"),
                },
                {
                    "model": "claude-3-haiku-20240307",
                    "total_requests": 5000,
                    "total_tokens": 5000000,
                    "cost": Decimal("5.00"),
                },
            ]

        mock_postgres.fetch = mock_fetch

        with patch("tools.monthly_cost_report.get_db", return_value=mock_postgres):
            report = await generate_monthly_report(year=2026, month=4)

            # Verify model breakdown
            assert len(report["models"]) == 2
            sonnet = next(m for m in report["models"] if "sonnet" in m["model"])
            assert sonnet["cost"] == Decimal("750.00")

    @pytest.mark.asyncio
    async def test_send_report_to_slack(self, mock_postgres, mock_httpx_client):
        """Test sending report to Slack."""
        from tools.monthly_cost_report import send_report_to_slack

        report_data = {
            "month": "2026-04",
            "total_cost": Decimal("1000.00"),
            "total_requests": 20000,
            "total_tokens": 50000000,
            "top_agents": [
                {"agent_name": "Claude Code", "cost": Decimal("500.00")},
                {"agent_name": "Roo Code", "cost": Decimal("300.00")},
            ],
            "top_teams": [
                {"team_name": "Engineering", "cost": Decimal("700.00")},
                {"team_name": "Data Science", "cost": Decimal("300.00")},
            ],
        }

        with patch("tools.monthly_cost_report.httpx.AsyncClient", return_value=mock_httpx_client):
            with patch("tools.monthly_cost_report.SLACK_WEBHOOK_URL", "https://hooks.slack.com/test"):
                await send_report_to_slack(report_data)

                mock_httpx_client.post.assert_called_once()
                call_args = mock_httpx_client.post.call_args

                # Verify message content
                message = call_args[1]["json"]
                message_str = str(message)
                assert "$1,000.00" in message_str or "1000" in message_str
                assert "Claude Code" in message_str
                assert "Engineering" in message_str

    @pytest.mark.asyncio
    async def test_report_format_markdown(self, mock_postgres):
        """Test report is formatted in Markdown for readability."""
        from tools.monthly_cost_report import format_report_markdown

        report_data = {
            "month": "2026-04",
            "total_cost": Decimal("1000.00"),
            "total_requests": 20000,
            "agents": [
                {"agent_name": "Claude Code", "cost": Decimal("500.00")},
                {"agent_name": "Roo Code", "cost": Decimal("300.00")},
            ],
        }

        markdown = format_report_markdown(report_data)

        # Verify Markdown formatting
        assert "# Monthly Cost Report" in markdown or "## " in markdown
        assert "|" in markdown  # Table format
        assert "Claude Code" in markdown
        assert "$500.00" in markdown or "500" in markdown

    @pytest.mark.asyncio
    async def test_query_date_range(self, mock_postgres):
        """Test query covers entire month (e.g., April 1-30)."""
        from tools.monthly_cost_report import generate_monthly_report

        captured_query = None

        async def mock_fetch(query, *args, **kwargs):
            nonlocal captured_query
            captured_query = query
            return []

        mock_postgres.fetch = mock_fetch

        with patch("tools.monthly_cost_report.get_db", return_value=mock_postgres):
            await generate_monthly_report(year=2026, month=4)

            # Verify query includes correct date range
            assert captured_query is not None
            assert "2026-04-01" in captured_query
            assert "2026-04-30" in captured_query or "2026-05-01" in captured_query

    @pytest.mark.asyncio
    async def test_cost_calculation_accuracy(self):
        """Test cost calculation matches pricing."""
        from tools.monthly_cost_report import calculate_cost

        # Claude 3.5 Sonnet: $3/M prompt, $15/M completion
        cost = calculate_cost(
            model="claude-3-5-sonnet-20241022",
            prompt_tokens=1000000,
            completion_tokens=1000000
        )

        expected = (1000000 * 0.003 / 1000) + (1000000 * 0.015 / 1000)
        assert float(cost) == expected  # $3 + $15 = $18

        # Claude 3 Haiku: $0.25/M prompt, $1.25/M completion
        cost = calculate_cost(
            model="claude-3-haiku-20240307",
            prompt_tokens=1000000,
            completion_tokens=1000000
        )

        expected = (1000000 * 0.00025 / 1000) + (1000000 * 0.00125 / 1000)
        assert float(cost) == expected  # $0.25 + $1.25 = $1.50


@pytest.mark.integration
@pytest.mark.monitoring
@pytest.mark.slow
class TestMonthlyCostReportCron:
    """Test monthly cost report cron job scheduling."""

    def test_cron_schedule_monthly(self):
        """Test cron job runs on 1st of each month."""
        import yaml

        with open("docker-compose.yml", "r") as f:
            compose = yaml.safe_load(f)

        monitoring_worker = compose["services"]["monitoring-worker"]
        cron_config = str(monitoring_worker)

        # Verify monthly schedule (0 9 1 * *)
        assert "1 * *" in cron_config or "monthly_cost_report" in cron_config

    @pytest.mark.asyncio
    async def test_generate_report_for_previous_month(self, mock_postgres):
        """Test report generates for previous month when run on 1st."""
        from tools.monthly_cost_report import get_report_month

        # Mock today as April 1, 2026
        with patch("tools.monthly_cost_report.datetime") as mock_dt:
            mock_dt.now.return_value = datetime(2026, 4, 1, 9, 0, 0, tzinfo=timezone.utc)
            mock_dt.side_effect = lambda *args, **kw: datetime(*args, **kw)

            year, month = get_report_month()

            # Should return March 2026
            assert year == 2026
            assert month == 3


@pytest.mark.integration
@pytest.mark.monitoring
class TestCostOptimizationInsights:
    """Test cost optimization insights in report."""

    @pytest.mark.asyncio
    async def test_identify_high_cost_agents(self, mock_postgres):
        """Test identifying agents with unusually high costs."""
        from tools.monthly_cost_report import identify_high_cost_agents

        async def mock_fetch(*args, **kwargs):
            return [
                {"agent_id": "agent-1", "agent_name": "Agent 1", "cost": Decimal("500.00"), "avg_cost_per_request": Decimal("0.05")},
                {"agent_id": "agent-2", "agent_name": "Agent 2", "cost": Decimal("100.00"), "avg_cost_per_request": Decimal("0.01")},
                {"agent_id": "agent-3", "agent_name": "Agent 3", "cost": Decimal("1500.00"), "avg_cost_per_request": Decimal("0.50")},  # Outlier
            ]

        mock_postgres.fetch = mock_fetch

        with patch("tools.monthly_cost_report.get_db", return_value=mock_postgres):
            high_cost = await identify_high_cost_agents(threshold=Decimal("1000.00"))

            # Should identify Agent 3
            assert len(high_cost) >= 1
            assert any(a["agent_name"] == "Agent 3" for a in high_cost)

    @pytest.mark.asyncio
    async def test_suggest_fallback_candidates(self, mock_postgres):
        """Test suggesting agents that should use fallback models."""
        from tools.monthly_cost_report import suggest_fallback_candidates

        async def mock_fetch(*args, **kwargs):
            return [
                {
                    "agent_id": "agent-1",
                    "agent_name": "Simple QA Bot",
                    "model": "claude-3-5-sonnet-20241022",
                    "avg_tokens_per_request": 500,  # Low complexity
                    "cost": Decimal("200.00")
                },
                {
                    "agent_id": "agent-2",
                    "agent_name": "Code Generator",
                    "model": "claude-3-5-sonnet-20241022",
                    "avg_tokens_per_request": 5000,  # High complexity
                    "cost": Decimal("500.00")
                },
            ]

        mock_postgres.fetch = mock_fetch

        with patch("tools.monthly_cost_report.get_db", return_value=mock_postgres):
            candidates = await suggest_fallback_candidates()

            # Simple QA Bot should be suggested for Haiku
            assert any(c["agent_name"] == "Simple QA Bot" for c in candidates)

    @pytest.mark.asyncio
    async def test_calculate_potential_savings(self, mock_postgres):
        """Test calculating potential savings with Haiku fallback."""
        from tools.monthly_cost_report import calculate_potential_savings

        # Agent using Sonnet that could use Haiku
        agent_data = {
            "current_model": "claude-3-5-sonnet-20241022",
            "prompt_tokens": 10000000,
            "completion_tokens": 5000000,
            "current_cost": Decimal("105.00"),  # Sonnet pricing
        }

        savings = calculate_potential_savings(agent_data)

        # Haiku cost: (10M * 0.00025) + (5M * 0.00125) = $2.50 + $6.25 = $8.75
        # Savings: $105 - $8.75 = $96.25
        assert savings["potential_savings"] > Decimal("90.00")
        assert savings["savings_percent"] > 0.90  # >90% savings
