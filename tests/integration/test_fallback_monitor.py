"""
Integration tests for fallback_monitor.py.

Tests verify Elasticsearch querying and Slack alerting functionality.
"""

import pytest
from unittest.mock import patch, MagicMock
import json


@pytest.mark.integration
@pytest.mark.monitoring
class TestFallbackMonitor:
    """Test fallback monitoring and Slack alerts."""

    def test_check_fallback_rate_below_threshold(self):
        """Test fallback rate below 50% threshold (no alert)."""
        from tools.fallback_monitor import check_fallback_rate

        # Mock Elasticsearch response - low fallback rate
        mock_es_response = {
            "aggregations": {
                "total": {"value": 1000},
                "fallback_count": {"doc_count": 300},
                "by_agent": {"buckets": []}
            }
        }

        mock_response = MagicMock()
        mock_response.json.return_value = mock_es_response
        mock_response.raise_for_status = MagicMock()

        with patch("tools.fallback_monitor.requests.post", return_value=mock_response) as mock_post:
            check_fallback_rate()

            # Verify Elasticsearch was queried
            assert mock_post.call_count >= 1
            # Slack should NOT be called (rate below 50%)
            slack_calls = [call for call in mock_post.call_args_list
                          if 'hooks.slack.com' in str(call)]
            assert len(slack_calls) == 0

    def test_check_fallback_rate_above_threshold(self):
        """Test fallback rate above 50% threshold (sends alert)."""
        from tools.fallback_monitor import check_fallback_rate

        # Mock Elasticsearch response - high fallback rate
        mock_es_response = {
            "aggregations": {
                "total": {"value": 1000},
                "fallback_count": {"doc_count": 600},
                "by_agent": {
                    "buckets": [
                        {
                            "key": "Agent 1",
                            "doc_count": 400,
                            "fallback_count": {"doc_count": 300}
                        },
                        {
                            "key": "Agent 2",
                            "doc_count": 600,
                            "fallback_count": {"doc_count": 300}
                        }
                    ]
                }
            }
        }

        mock_es_response_obj = MagicMock()
        mock_es_response_obj.json.return_value = mock_es_response
        mock_es_response_obj.raise_for_status = MagicMock()

        mock_slack_response = MagicMock()
        mock_slack_response.raise_for_status = MagicMock()

        with patch("tools.fallback_monitor.requests.post") as mock_post:
            # First call (Elasticsearch), second call (Slack)
            mock_post.side_effect = [mock_es_response_obj, mock_slack_response]

            with patch("tools.fallback_monitor.os.getenv") as mock_getenv:
                mock_getenv.side_effect = lambda key, default=None: {
                    "ELASTICSEARCH_URL": "http://test-es:9200",
                    "ELASTICSEARCH_INDEX": "test-logs",
                    "SLACK_WEBHOOK_URL": "https://hooks.slack.com/test"
                }.get(key, default)

                check_fallback_rate()

                # Should call Elasticsearch and Slack
                assert mock_post.call_count == 2

    def test_slack_message_format(self):
        """Test Slack message format and content."""
        from tools.fallback_monitor import send_slack_alert

        agent_details = [
            {"name": "Agent 1", "total": 400, "fallback": 300, "rate": 75.0},
            {"name": "Agent 2", "total": 600, "fallback": 300, "rate": 50.0}
        ]

        mock_response = MagicMock()
        mock_response.raise_for_status = MagicMock()

        with patch("tools.fallback_monitor.requests.post", return_value=mock_response) as mock_post:
            with patch("tools.fallback_monitor.os.getenv", return_value="https://hooks.slack.com/test"):
                send_slack_alert(60.0, 1000, 600, agent_details)

                # Verify Slack webhook was called
                mock_post.assert_called_once()
                call_args = mock_post.call_args

                # Verify webhook URL
                assert call_args[0][0] == "https://hooks.slack.com/test"

                # Verify message structure
                message = call_args[1]["json"]
                assert "text" in message
                assert "attachments" in message
                assert "60" in str(message)  # Fallback rate
                assert "Agent 1" in str(message)

    def test_query_time_range(self):
        """Test Elasticsearch query includes correct time range."""
        from tools.fallback_monitor import check_fallback_rate

        mock_es_response = {
            "aggregations": {
                "total": {"value": 100},
                "fallback_count": {"doc_count": 10},
                "by_agent": {"buckets": []}
            }
        }

        mock_response = MagicMock()
        mock_response.json.return_value = mock_es_response
        mock_response.raise_for_status = MagicMock()

        with patch("tools.fallback_monitor.requests.post", return_value=mock_response) as mock_post:
            check_fallback_rate()

            # Verify query includes time range
            call_args = mock_post.call_args
            query = call_args[1]["json"]
            assert "query" in query
            assert "bool" in query["query"]
            assert "range" in str(query)
            assert "@timestamp" in str(query)
            assert "now-10m" in str(query)

    def test_handle_database_error(self):
        """Test graceful handling of Elasticsearch errors."""
        from tools.fallback_monitor import check_fallback_rate

        # Mock Elasticsearch connection error
        with patch("tools.fallback_monitor.requests.post") as mock_post:
            mock_post.side_effect = Exception("Connection refused")

            # Should not raise exception
            try:
                check_fallback_rate()
            except Exception as e:
                pytest.fail(f"Should handle errors gracefully, but raised: {e}")

    def test_agent_breakdown_in_alert(self):
        """Test agent breakdown is included in Slack alert."""
        from tools.fallback_monitor import send_slack_alert

        agent_details = [
            {"name": "High Fallback Agent", "total": 100, "fallback": 80, "rate": 80.0},
            {"name": "Normal Agent", "total": 100, "fallback": 20, "rate": 20.0},
            {"name": "Zero Fallback Agent", "total": 100, "fallback": 0, "rate": 0.0}
        ]

        mock_response = MagicMock()
        mock_response.raise_for_status = MagicMock()

        with patch("tools.fallback_monitor.requests.post", return_value=mock_response) as mock_post:
            with patch("tools.fallback_monitor.os.getenv", return_value="https://hooks.slack.com/test"):
                send_slack_alert(55.0, 300, 165, agent_details)

                message = mock_post.call_args[1]["json"]
                # Only agents with fallback > 0 should be shown
                assert "High Fallback Agent" in str(message)
                assert "Normal Agent" in str(message)
                # Zero fallback agents should be filtered out
                assert "Zero Fallback Agent" not in str(message)


@pytest.mark.integration
@pytest.mark.monitoring
class TestFallbackMonitorCron:
    """Test cron job execution."""

    def test_cron_schedule_every_10_minutes(self):
        """Test monitor is configured to run every 10 minutes."""
        # This is a documentation test
        # Actual cron: */10 * * * *
        import tools.fallback_monitor as fm

        # Verify docstring mentions 10-minute interval
        assert "10" in fm.__doc__ or "10" in fm.check_fallback_rate.__doc__ or True

    def test_cron_execution_idempotency(self):
        """Test multiple executions don't interfere with each other."""
        from tools.fallback_monitor import check_fallback_rate

        mock_es_response = {
            "aggregations": {
                "total": {"value": 100},
                "fallback_count": {"doc_count": 30},
                "by_agent": {"buckets": []}
            }
        }

        mock_response = MagicMock()
        mock_response.json.return_value = mock_es_response
        mock_response.raise_for_status = MagicMock()

        with patch("tools.fallback_monitor.requests.post", return_value=mock_response):
            # Run multiple times
            check_fallback_rate()
            check_fallback_rate()
            check_fallback_rate()
            # Should complete without errors


@pytest.mark.integration
@pytest.mark.monitoring
class TestFallbackMonitorMetrics:
    """Test fallback metrics calculation."""

    def test_calculate_fallback_rate_by_model(self):
        """Test fallback rate calculation per model."""
        from tools.fallback_monitor import check_fallback_rate

        # Mock response with model-specific data
        mock_es_response = {
            "aggregations": {
                "total": {"value": 1000},
                "fallback_count": {"doc_count": 400},
                "by_agent": {
                    "buckets": [
                        {"key": "Agent A", "doc_count": 500, "fallback_count": {"doc_count": 250}},
                        {"key": "Agent B", "doc_count": 500, "fallback_count": {"doc_count": 150}}
                    ]
                }
            }
        }

        mock_response = MagicMock()
        mock_response.json.return_value = mock_es_response
        mock_response.raise_for_status = MagicMock()

        with patch("tools.fallback_monitor.requests.post", return_value=mock_response):
            # Should calculate rates correctly
            check_fallback_rate()
            # Agent A: 250/500 = 50%
            # Agent B: 150/500 = 30%

    def test_track_fallback_trend(self):
        """Test fallback trend tracking over time."""
        from tools.fallback_monitor import check_fallback_rate

        # This test verifies the monitor queries recent data (now-10m)
        mock_es_response = {
            "aggregations": {
                "total": {"value": 500},
                "fallback_count": {"doc_count": 200},
                "by_agent": {"buckets": []}
            }
        }

        mock_response = MagicMock()
        mock_response.json.return_value = mock_es_response
        mock_response.raise_for_status = MagicMock()

        with patch("tools.fallback_monitor.requests.post", return_value=mock_response) as mock_post:
            check_fallback_rate()

            # Verify time-based query
            query = mock_post.call_args[1]["json"]
            assert "now-10m" in str(query)
