"""Dashboard routes (landing page and user dashboard)"""

import logging
from fastapi import APIRouter, Request, Depends
from fastapi.responses import HTMLResponse, RedirectResponse

from auth_service.models import UserSession
from auth_service.services import SessionService, LiteLLMClient
from auth_service.dependencies import get_session_cookie, get_session_service, get_litellm_client, get_current_user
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
        <style>
            body { font-family: Arial, sans-serif; text-align: center; padding: 50px; }
            .btn {
                display: inline-block;
                padding: 15px 30px;
                background: #007bff;
                color: white;
                text-decoration: none;
                border-radius: 5px;
                margin: 20px;
            }
            .btn:hover { background: #0056b3; }
        </style>
    </head>
    <body>
        <h1>🚀 Enterprise LLM Gateway</h1>
        <p>Secure, scalable LLM proxy for 6000-8000 concurrent users</p>
        <a href="/auth/sso-redirect" class="btn">Login with SSO</a>
    </body>
    </html>
    """)


@router.get("/dashboard")
async def dashboard(
    request: Request,
    user: UserSession = Depends(get_current_user),
    litellm_client: LiteLLMClient = Depends(get_litellm_client),
):
    """User dashboard"""
    # Get usage stats
    try:
        usage_data = await litellm_client.get_daily_usage(user.user_id)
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
            <h2>🔑 API Keys</h2>
            <a href="/keys" class="btn">Manage API Keys</a>
        </div>

        <div class="card">
            <h2>📈 Usage</h2>
            <a href="/usage" class="btn">View Usage Statistics</a>
        </div>

        {f'''<div class="card">
            <h2>⚙️ Admin Panel</h2>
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
async def health(litellm_client: LiteLLMClient = Depends(get_litellm_client)):
    """Health check endpoint"""
    # Check Redis
    try:
        redis = await get_redis()
        await redis.ping()
        redis_ok = True
    except Exception:
        redis_ok = False

    # Check LiteLLM
    litellm_ok = await litellm_client.health_check()

    return {
        "status": "healthy" if (redis_ok and litellm_ok) else "degraded",
        "redis_connected": redis_ok,
        "litellm_connected": litellm_ok,
        "version": "2.0.0",
    }
