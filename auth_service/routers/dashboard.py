"""Dashboard routes (landing page and user dashboard)"""

import logging
from fastapi import APIRouter, Request, Depends
from fastapi.responses import HTMLResponse, RedirectResponse

from auth_service.models import UserSession
from auth_service.services import SessionService
from auth_service.services.database_client import DatabaseClient
from auth_service.dependencies import get_session_cookie, get_session_service, get_database_client, get_current_user
from auth_service.utils import get_redis
from auth_service.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(tags=["dashboard"])


@router.get("/")
async def index(
    request: Request,
    session_service: SessionService = Depends(get_session_service),
):
    """Landing page"""
    session_id = get_session_cookie(request)
    if session_id:
        session = await session_service.get_session(session_id)
        if session:
            return RedirectResponse(url="/dashboard")

    return HTMLResponse("""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Enterprise LLM Gateway</title>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <style>
            * { margin: 0; padding: 0; box-sizing: border-box; }
            body {
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif;
                background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                min-height: 100vh;
                display: flex;
                align-items: center;
                justify-content: center;
                padding: 20px;
            }
            .container {
                background: white;
                border-radius: 16px;
                box-shadow: 0 20px 60px rgba(0,0,0,0.3);
                padding: 60px 40px;
                max-width: 500px;
                width: 100%;
                text-align: center;
            }
            .logo {
                font-size: 64px;
                margin-bottom: 20px;
                animation: float 3s ease-in-out infinite;
            }
            @keyframes float {
                0%, 100% { transform: translateY(0px); }
                50% { transform: translateY(-10px); }
            }
            h1 {
                color: #2d3748;
                font-size: 32px;
                margin-bottom: 10px;
                font-weight: 700;
            }
            .subtitle {
                color: #718096;
                font-size: 16px;
                margin-bottom: 40px;
                line-height: 1.6;
            }
            .features {
                text-align: left;
                margin: 30px 0;
                padding: 20px;
                background: #f7fafc;
                border-radius: 8px;
            }
            .feature {
                display: flex;
                align-items: center;
                margin: 12px 0;
                color: #4a5568;
            }
            .feature-icon {
                font-size: 20px;
                margin-right: 12px;
            }
            .btn {
                display: inline-block;
                padding: 16px 40px;
                background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                color: white;
                text-decoration: none;
                border-radius: 8px;
                font-size: 16px;
                font-weight: 600;
                transition: all 0.3s ease;
                box-shadow: 0 4px 15px rgba(102, 126, 234, 0.4);
            }
            .btn:hover {
                transform: translateY(-2px);
                box-shadow: 0 6px 20px rgba(102, 126, 234, 0.6);
            }
            .footer {
                margin-top: 30px;
                color: #a0aec0;
                font-size: 14px;
            }
            .stats {
                display: flex;
                justify-content: space-around;
                margin: 30px 0;
            }
            .stat {
                text-align: center;
            }
            .stat-number {
                font-size: 24px;
                font-weight: 700;
                color: #667eea;
            }
            .stat-label {
                font-size: 12px;
                color: #718096;
                margin-top: 5px;
            }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="logo">🚀</div>
            <h1>Enterprise LLM Gateway</h1>
            <p class="subtitle">Secure, scalable Claude API proxy with advanced rate limiting and team management</p>

            <div class="stats">
                <div class="stat">
                    <div class="stat-number">6K-8K</div>
                    <div class="stat-label">Concurrent Users</div>
                </div>
                <div class="stat">
                    <div class="stat-number">99.9%</div>
                    <div class="stat-label">Uptime SLA</div>
                </div>
                <div class="stat">
                    <div class="stat-number">&lt;5ms</div>
                    <div class="stat-label">Hot Path Latency</div>
                </div>
            </div>

            <div class="features">
                <div class="feature">
                    <span class="feature-icon">🔐</span>
                    <span>SSO Authentication (JWT RS256)</span>
                </div>
                <div class="feature">
                    <span class="feature-icon">🚦</span>
                    <span>Advanced Rate Limiting & Throttling</span>
                </div>
                <div class="feature">
                    <span class="feature-icon">👥</span>
                    <span>Team-based Policy Management</span>
                </div>
                <div class="feature">
                    <span class="feature-icon">📊</span>
                    <span>Real-time Usage Monitoring</span>
                </div>
                <div class="feature">
                    <span class="feature-icon">💰</span>
                    <span>Cost Tracking & Attribution</span>
                </div>
            </div>

            <a href="/auth/sso-redirect" class="btn">🔓 Login with SSO</a>

            <div class="footer">
                <p>Enterprise-grade LLM infrastructure</p>
                <p style="margin-top: 5px;">Powered by LiteLLM • Anthropic Claude</p>
            </div>
        </div>
    </body>
    </html>
    """)


@router.get("/dashboard")
async def dashboard(
    request: Request,
    user: UserSession = Depends(get_current_user),
    db_client: DatabaseClient = Depends(get_database_client),
):
    """User dashboard"""
    # Get usage stats
    try:
        usage_data = await db_client.get_daily_usage(user.user_id)
    except Exception:
        usage_data = []

    # Get current policy
    redis = await get_redis()
    policy_raw = await redis.get("rate_limit:config")
    if policy_raw:
        import json
        policy = json.loads(policy_raw)
    else:
        policy = {
            "daily_token_bucket": settings.daily_token_bucket,
            "rpm_limit": settings.throttled_rpm,
        }

    return HTMLResponse(f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Dashboard - Enterprise LLM Gateway</title>
        <style>
            body {{ font-family: Arial, sans-serif; margin: 0; padding: 20px; }}
            .header {{ background: #007bff; color: white; padding: 20px; margin: -20px -20px 20px -20px; }}
            .card {{ background: white; border: 1px solid #ddd; border-radius: 8px; padding: 20px; margin: 20px 0; }}
            .btn {{ padding: 10px 20px; background: #007bff; color: white; text-decoration: none; border-radius: 5px; display: inline-block; margin: 5px; }}
            .btn:hover {{ background: #0056b3; }}
            .btn-danger {{ background: #dc3545; }}
            .btn-danger:hover {{ background: #c82333; }}
        </style>
    </head>
    <body>
        <div class="header">
            <h1>Dashboard</h1>
            <p>Welcome, {user.name} ({user.email})</p>
            <p>Role: {user.role}</p>
        </div>

        <div class="card">
            <h2>📊 Rate Limit Policy</h2>
            <p><strong>Daily Token Bucket:</strong> {policy['daily_token_bucket']:,} tokens</p>
            <p><strong>RPM Limit (when exceeded):</strong> {policy['rpm_limit']} requests/minute</p>
        </div>

        <div class="card">
            <h2>🎫 JWT Token</h2>
            <p>Your current JWT token for API access</p>
            <a href="/keys/jwt-token-ui" class="btn">View & Manage JWT Token</a>
            <a href="/keys/jwt-token" class="btn" style="background: #6c757d;">Get JSON (API)</a>
        </div>

        <div class="card">
            <h2>🔑 API Keys</h2>
            <p>Create and manage long-lived API keys</p>
            <a href="/keys" class="btn">Manage API Keys</a>
        </div>

        <div class="card">
            <h2>📈 Usage</h2>
            <p>View your token usage and statistics</p>
            <a href="/usage" class="btn">View Usage Statistics</a>
        </div>

        {f'''<div class="card">
            <h2>⚙️ Admin Panel</h2>
            <a href="/admin/dashboard" class="btn" style="background: #6f42c1;">🎛️ Admin Dashboard</a>
            <a href="/admin/teams-ui" class="btn">👥 Manage Teams</a>
            <a href="/admin/agents-ui" class="btn">🤖 Manage Agents</a>
            <a href="/admin/policies-ui" class="btn">⚙️ Manage Policies</a>
            <a href="/admin/rate-limit" class="btn">📊 Global Rate Limits</a>
        </div>''' if user.role == "proxy_admin" else ''}

        <div class="card">
            <a href="/auth/logout" class="btn btn-danger">Logout</a>
        </div>
    </body>
    </html>
    """)


@router.get("/health")
async def health(db_client: DatabaseClient = Depends(get_database_client)):
    """Health check endpoint"""
    # Check Redis
    try:
        redis = await get_redis()
        await redis.ping()
        redis_ok = True
    except Exception:
        redis_ok = False

    # Check PostgreSQL
    postgres_ok = await db_client.health_check()

    return {
        "status": "healthy" if (redis_ok and postgres_ok) else "degraded",
        "redis_connected": redis_ok,
        "postgres_connected": postgres_ok,
        "version": "2.0.0",
    }


# ============================================================================
# Budget API Endpoints (Migration 006)
# ============================================================================

@router.get("/api/v1/usage/cost")
async def get_user_cost(
    user: UserSession = Depends(get_current_user),
    db_client: DatabaseClient = Depends(get_database_client),
):
    """
    Get current user's cost usage and budget status.

    Returns:
        {
            "user_id": str,
            "daily_cost": float,
            "daily_limit": float,
            "daily_percentage": float,
            "daily_remaining": float,
            "monthly_cost": float,
            "monthly_limit": float,
            "monthly_percentage": float,
            "monthly_remaining": float,
            "status": "ok" | "warning" | "critical",
            "warnings": List[str],
            "thresholds": {
                "threshold_1": int,
                "threshold_2": int
            }
        }

    Example:
        GET /api/v1/usage/cost
        Authorization: Bearer <jwt>

        {
            "user_id": "user-123",
            "daily_cost": 4.50,
            "daily_limit": 10.00,
            "daily_percentage": 45.0,
            "daily_remaining": 5.50,
            "status": "ok",
            "warnings": []
        }
    """
    try:
        # Import database manager (from LiteLLM proxy)
        import sys
        import os
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../..'))
        from database import db_manager

        # Get cost summary (combines Redis + PostgreSQL)
        summary = await db_manager.get_user_cost_summary(user.user_id)

        # Get global thresholds
        thresholds = await db_manager.get_global_budget_thresholds()

        # Calculate overall status
        max_pct = max(summary["daily_percentage"], summary["monthly_percentage"])

        if max_pct >= thresholds["threshold_2"]:
            status = "critical"
        elif max_pct >= thresholds["threshold_1"]:
            status = "warning"
        else:
            status = "ok"

        # Generate warnings
        warnings = []
        if summary["daily_percentage"] >= thresholds["threshold_2"]:
            warnings.append(
                f"Daily budget at {summary['daily_percentage']:.1f}% (critical) - "
                f"${summary['daily_cost']:.2f} of ${summary['daily_limit']:.2f} used"
            )
        elif summary["daily_percentage"] >= thresholds["threshold_1"]:
            warnings.append(
                f"Daily budget at {summary['daily_percentage']:.1f}% (warning) - "
                f"${summary['daily_cost']:.2f} of ${summary['daily_limit']:.2f} used"
            )

        if summary["monthly_percentage"] >= thresholds["threshold_2"]:
            warnings.append(
                f"Monthly budget at {summary['monthly_percentage']:.1f}% (critical) - "
                f"${summary['monthly_cost']:.2f} of ${summary['monthly_limit']:.2f} used"
            )
        elif summary["monthly_percentage"] >= thresholds["threshold_1"]:
            warnings.append(
                f"Monthly budget at {summary['monthly_percentage']:.1f}% (warning) - "
                f"${summary['monthly_cost']:.2f} of ${summary['monthly_limit']:.2f} used"
            )

        # Calculate remaining budgets
        daily_remaining = max(0, summary["daily_limit"] - summary["daily_cost"])
        monthly_remaining = max(0, summary["monthly_limit"] - summary["monthly_cost"])

        return {
            **summary,
            "daily_remaining": round(daily_remaining, 2),
            "monthly_remaining": round(monthly_remaining, 2),
            "status": status,
            "warnings": warnings,
            "thresholds": thresholds
        }

    except Exception as e:
        logger.error(f"Error getting cost usage for user={user.user_id}: {e}", exc_info=True)
        return {
            "error": "Failed to retrieve cost usage",
            "user_id": user.user_id,
            "daily_cost": 0.0,
            "daily_limit": 0.0,
            "daily_percentage": 0.0,
            "daily_remaining": 0.0,
            "monthly_cost": 0.0,
            "monthly_limit": 0.0,
            "monthly_percentage": 0.0,
            "monthly_remaining": 0.0,
            "status": "error",
            "warnings": [str(e)],
            "thresholds": {"threshold_1": 80, "threshold_2": 90}
        }
