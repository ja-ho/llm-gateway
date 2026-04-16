"""Admin panel routes (rate limit management)"""

import json
import logging
from fastapi import APIRouter, Request, HTTPException, Depends, Form, status
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse

from auth_service.models import UserSession
from auth_service.dependencies import require_admin
from auth_service.utils import get_redis
from auth_service.config import settings
from database import db_manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/rate-limit")
async def admin_rate_limit_page(
    request: Request,
    user: UserSession = Depends(require_admin),
):
    """Admin: Rate limit management page"""
    redis = await get_redis()

    # Get current policy
    policy_raw = await redis.get("rate_limit:config")
    if policy_raw:
        current_policy = json.loads(policy_raw)
    else:
        current_policy = {
            "daily_token_bucket": settings.daily_token_bucket,
            "rpm_limit": settings.throttled_rpm,
        }

    # Get pending policy
    pending_raw = await redis.get("rate_limit:config:pending")
    pending_policy = json.loads(pending_raw) if pending_raw else None

    pending_html = ""
    if pending_policy:
        pending_html = f"""
        <div class="card pending">
            <h3>⏰ Pending Policy (applies at midnight)</h3>
            <p><strong>Daily Token Bucket:</strong> {pending_policy['daily_token_bucket']:,}</p>
            <p><strong>RPM Limit:</strong> {pending_policy['rpm_limit']}</p>
            <form action="/admin/rate-limit/policy/pending" method="POST" style="display:inline">
                <input type="hidden" name="_method" value="DELETE">
                <button type="submit" class="btn btn-danger">Cancel Pending</button>
            </form>
        </div>
        """

    return HTMLResponse(f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Admin: Rate Limit - Enterprise LLM Gateway</title>
        <style>
            body {{ font-family: Arial, sans-serif; padding: 20px; }}
            .card {{ background: white; border: 1px solid #ddd; border-radius: 8px; padding: 20px; margin: 20px 0; }}
            .card.pending {{ border-color: #ffc107; background: #fff3cd; }}
            .btn {{ padding: 10px 20px; background: #007bff; color: white; border: none; border-radius: 5px; cursor: pointer; margin: 5px; }}
            .btn:hover {{ background: #0056b3; }}
            .btn-danger {{ background: #dc3545; }}
            .btn-danger:hover {{ background: #c82333; }}
            input {{ padding: 8px; margin: 5px; width: 200px; }}
        </style>
    </head>
    <body>
        <h1>⚙️ Rate Limit Management</h1>

        <div class="card">
            <h2>📊 Current Policy (Active Now)</h2>
            <p><strong>Daily Token Bucket:</strong> {current_policy['daily_token_bucket']:,} tokens</p>
            <p><strong>RPM Limit:</strong> {current_policy['rpm_limit']} requests/minute</p>
        </div>

        {pending_html}

        <div class="card">
            <h2>🔧 Update Policy</h2>
            <form action="/admin/rate-limit/policy" method="POST">
                <label>Daily Token Bucket:</label><br>
                <input type="number" name="daily_token_bucket" value="{current_policy['daily_token_bucket']}" required><br>

                <label>RPM Limit (when exceeded):</label><br>
                <input type="number" name="rpm_limit" value="{current_policy['rpm_limit']}" required><br><br>

                <button type="submit" name="action" value="schedule" class="btn">Schedule for Midnight</button>
                <button type="submit" name="action" value="now" class="btn">Apply Now</button>
            </form>
        </div>

        <a href="/dashboard" class="btn">Back to Dashboard</a>
    </body>
    </html>
    """)


@router.post("/rate-limit/policy")
async def update_rate_limit_policy(
    request: Request,
    daily_token_bucket: int = Form(...),
    rpm_limit: int = Form(...),
    action: str = Form("schedule"),
    user: UserSession = Depends(require_admin),
):
    """Admin: Update rate limit policy"""
    policy = {"daily_token_bucket": daily_token_bucket, "rpm_limit": rpm_limit}
    redis = await get_redis()

    if action == "now":
        # Apply immediately
        await redis.set("rate_limit:config", json.dumps(policy))
        await redis.delete("rate_limit:config:pending")
        logger.info(f"Rate limit policy updated immediately by {user.user_id}: {policy}")
        message = "✅ Policy applied immediately"
    else:
        # Schedule for midnight
        await redis.set("rate_limit:config:pending", json.dumps(policy))
        logger.info(f"Rate limit policy scheduled for midnight by {user.user_id}: {policy}")
        message = "✅ Policy scheduled for midnight"

    return HTMLResponse(f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Policy Updated</title>
        <meta http-equiv="refresh" content="2;url=/admin/rate-limit">
        <style>
            body {{ font-family: Arial, sans-serif; padding: 20px; text-align: center; }}
        </style>
    </head>
    <body>
        <h1>{message}</h1>
        <p>Redirecting...</p>
    </body>
    </html>
    """)


@router.post("/rate-limit/policy/pending")
async def cancel_pending_policy(
    request: Request,
    user: UserSession = Depends(require_admin),
):
    """Admin: Cancel pending policy"""
    redis = await get_redis()
    await redis.delete("rate_limit:config:pending")
    logger.info(f"Pending policy cancelled by {user.user_id}")

    return RedirectResponse(url="/admin/rate-limit", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/users/{user_id}/invalidate-cache")
async def invalidate_user_cache(
    user_id: str,
    user: UserSession = Depends(require_admin),
):
    """
    Admin: Invalidate user policy cache (for immediate limit adjustment)

    Use case: When admin updates user's daily limit in PostgreSQL,
    this endpoint forces immediate application by deleting Redis cache.

    Cache keys invalidated:
    - policy:daily_limit:{user_id}
    - auth:api_key:* (if user has API key)
    """
    redis = await get_redis()

    # Delete user policy cache
    policy_key = f"policy:daily_limit:{user_id}"
    deleted_policy = await redis.delete(policy_key)

    # Delete auth cache (we need to find API key hash from DB)
    # For now, delete all auth keys (will be repopulated on next request)
    # In production, you might want to query DB for specific user's API key hash
    auth_pattern = f"auth:api_key:*"
    auth_keys = []
    async for key in redis.scan_iter(match=auth_pattern):
        auth_keys.append(key)

    deleted_auth = 0
    if auth_keys:
        deleted_auth = await redis.delete(*auth_keys)

    logger.info(
        f"Cache invalidated by {user.user_id} for user {user_id}: "
        f"policy_cache={deleted_policy}, auth_cache={deleted_auth}"
    )

    return {
        "message": f"Cache invalidated for user: {user_id}",
        "details": {
            "user_id": user_id,
            "policy_cache_deleted": deleted_policy > 0,
            "auth_cache_deleted": deleted_auth,
        }
    }


@router.post("/users/{user_id}/block")
async def block_user(
    user_id: str,
    reason: str = Form("Administrative action"),
    user: UserSession = Depends(require_admin),
):
    """
    Admin: Block user immediately (Kill Switch for UC 2.2)

    Actions:
    1. Set is_active = FALSE in PostgreSQL
    2. Invalidate all caches
    3. Block takes effect on next request

    Use case: Malicious user detection, security incident response
    """
    # Import here to avoid circular dependency
    from database import db_manager

    redis = await get_redis()

    # Ensure database manager is initialized
    if not db_manager.pool:
        await db_manager.initialize()

    # 1. Block user in PostgreSQL
    blocked = await db_manager.block_user(user_id)

    if not blocked:
        raise HTTPException(
            status_code=404,
            detail=f"User {user_id} not found or already blocked"
        )

    # 2. Invalidate user policy cache
    await redis.delete(f"policy:daily_limit:{user_id}")

    # 3. Delete all auth caches to force re-authentication on next request
    auth_keys = []
    async for key in redis.scan_iter(match="auth:api_key:*"):
        auth_keys.append(key)

    deleted_count = 0
    if auth_keys:
        deleted_count = await redis.delete(*auth_keys)

    logger.warning(
        f"🚨 KILL SWITCH: User {user_id} blocked by admin {user.user_id}. "
        f"Reason: {reason}. Auth caches invalidated: {deleted_count}"
    )

    return {
        "message": f"✅ User {user_id} blocked successfully",
        "details": {
            "user_id": user_id,
            "reason": reason,
            "blocked_by": user.user_id,
            "blocked_at": "immediate",
            "database_updated": True,
            "cache_invalidated": deleted_count,
            "note": "User will be denied access on next authentication attempt"
        }
    }


@router.post("/users/{user_id}/unblock")
async def unblock_user(
    user_id: str,
    user: UserSession = Depends(require_admin),
):
    """Admin: Unblock user (restore access)"""
    from database import db_manager

    redis = await get_redis()

    if not db_manager.pool:
        await db_manager.initialize()

    # Unblock user in PostgreSQL
    unblocked = await db_manager.unblock_user(user_id)

    if not unblocked:
        raise HTTPException(
            status_code=404,
            detail=f"User {user_id} not found or already active"
        )

    # Invalidate caches
    await redis.delete(f"policy:daily_limit:{user_id}")

    auth_keys = []
    async for key in redis.scan_iter(match="auth:api_key:*"):
        auth_keys.append(key)

    if auth_keys:
        await redis.delete(*auth_keys)

    logger.info(f"User {user_id} unblocked by admin {user.user_id}")

    return {
        "message": f"✅ User {user_id} unblocked successfully",
        "details": {
            "user_id": user_id,
            "unblocked_by": user.user_id,
            "database_updated": True,
            "note": "User can now authenticate and access the API"
        }
    }


@router.post("/users/{user_id}/update-limit")
async def update_user_limit(
    user_id: str,
    daily_limit: int = Form(...),
    user: UserSession = Depends(require_admin),
):
    """
    Admin: Update user's daily token limit (UC 2.1)

    Actions:
    1. Update policy in PostgreSQL
    2. Invalidate Redis cache
    3. New limit applies on next request
    """
    from database import db_manager

    redis = await get_redis()

    if not db_manager.pool:
        await db_manager.initialize()

    # 1. Update in PostgreSQL
    updated = await db_manager.update_user_policy(user_id, daily_limit)

    if not updated:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to update limit for user {user_id}"
        )

    # 2. Invalidate Redis cache (critical for immediate effect!)
    await redis.delete(f"policy:daily_limit:{user_id}")

    logger.info(
        f"Daily limit updated for user {user_id}: {daily_limit:,} tokens "
        f"(by admin {user.user_id})"
    )

    return {
        "message": f"✅ Daily limit updated to {daily_limit:,} tokens",
        "details": {
            "user_id": user_id,
            "new_daily_limit": daily_limit,
            "updated_by": user.user_id,
            "database_updated": True,
            "cache_invalidated": True,
            "note": "New limit applies immediately on next request"
        }
    }


# ============================================================================
# Budget Threshold Management (Migration 006)
# ============================================================================

@router.get("/budget-thresholds")
async def admin_budget_thresholds_page(
    user: UserSession = Depends(require_admin)
):
    """
    Admin: Budget threshold management page (GET).

    Display global budget warning thresholds and allow editing.
    """
    from database import db_manager
    import sys
    import os

    # Ensure database initialized
    if not db_manager.pool:
        await db_manager.initialize()

    # Get current thresholds
    thresholds = await db_manager.get_global_budget_thresholds()

    return HTMLResponse(f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Budget Thresholds - Admin</title>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <style>
            body {{
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif;
                margin: 0;
                padding: 20px;
                background: #f5f5f5;
            }}
            .container {{
                max-width: 800px;
                margin: 0 auto;
                background: white;
                padding: 30px;
                border-radius: 8px;
                box-shadow: 0 2px 4px rgba(0,0,0,0.1);
            }}
            .header {{
                border-bottom: 2px solid #667eea;
                padding-bottom: 15px;
                margin-bottom: 30px;
            }}
            h1 {{
                color: #2d3748;
                margin: 0 0 10px 0;
            }}
            .warning-box {{
                background: #fff3cd;
                border: 2px solid #ffc107;
                border-radius: 6px;
                padding: 15px;
                margin: 20px 0;
                color: #856404;
            }}
            .current-values {{
                background: #e3f2fd;
                border-radius: 6px;
                padding: 20px;
                margin: 20px 0;
            }}
            .current-values h2 {{
                margin-top: 0;
                color: #1976d2;
            }}
            .value-row {{
                display: flex;
                justify-content: space-between;
                padding: 10px 0;
                border-bottom: 1px solid #ddd;
            }}
            .value-row:last-child {{
                border-bottom: none;
            }}
            .form-group {{
                margin: 20px 0;
            }}
            .form-group label {{
                display: block;
                margin-bottom: 8px;
                font-weight: 600;
                color: #4a5568;
            }}
            .form-group input {{
                width: 100%;
                padding: 12px;
                border: 2px solid #e2e8f0;
                border-radius: 6px;
                font-size: 16px;
                box-sizing: border-box;
            }}
            .form-group input:focus {{
                outline: none;
                border-color: #667eea;
            }}
            .form-group small {{
                display: block;
                margin-top: 5px;
                color: #718096;
                font-size: 14px;
            }}
            .btn {{
                padding: 12px 30px;
                background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                color: white;
                border: none;
                border-radius: 6px;
                font-size: 16px;
                font-weight: 600;
                cursor: pointer;
                transition: all 0.3s ease;
            }}
            .btn:hover {{
                transform: translateY(-2px);
                box-shadow: 0 4px 12px rgba(102, 126, 234, 0.4);
            }}
            .btn-secondary {{
                background: #6c757d;
                margin-left: 10px;
            }}
            .btn-secondary:hover {{
                background: #5a6268;
            }}
            .info-box {{
                background: #f0f4ff;
                border-left: 4px solid #667eea;
                padding: 15px;
                margin: 20px 0;
                border-radius: 4px;
            }}
            .info-box h3 {{
                margin-top: 0;
                color: #667eea;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>💰 Global Budget Thresholds</h1>
                <p style="color: #718096; margin: 5px 0 0 0;">Configure budget warning thresholds for all users</p>
            </div>

            <div class="warning-box">
                <strong>⚠️ Important:</strong> These thresholds apply to <strong>ALL teams globally</strong>.
                When a user's budget usage reaches these percentages, warning headers will be added to API responses.
            </div>

            <div class="current-values">
                <h2>📊 Current Thresholds</h2>
                <div class="value-row">
                    <span><strong>Warning Threshold (threshold_1):</strong></span>
                    <span style="font-size: 20px; color: #ff9800; font-weight: bold;">{thresholds['threshold_1']}%</span>
                </div>
                <div class="value-row">
                    <span><strong>Critical Threshold (threshold_2):</strong></span>
                    <span style="font-size: 20px; color: #f44336; font-weight: bold;">{thresholds['threshold_2']}%</span>
                </div>
            </div>

            <div class="info-box">
                <h3>How Thresholds Work</h3>
                <ul style="margin: 10px 0; padding-left: 20px; color: #4a5568;">
                    <li><strong>Warning (threshold_1):</strong> When budget usage ≥ {thresholds['threshold_1']}%, adds <code>X-Budget-Warning</code> and <code>X-Budget-Status: warning</code> headers</li>
                    <li><strong>Critical (threshold_2):</strong> When budget usage ≥ {thresholds['threshold_2']}%, changes <code>X-Budget-Status</code> to <code>critical</code></li>
                    <li>Applies to both daily and monthly budgets (uses maximum of the two)</li>
                </ul>
            </div>

            <h2 style="margin-top: 30px;">Update Thresholds</h2>
            <form method="POST" action="/admin/budget-thresholds">
                <div class="form-group">
                    <label for="threshold_1">⚠️ Warning Threshold (%):</label>
                    <input
                        type="number"
                        id="threshold_1"
                        name="threshold_1"
                        value="{thresholds['threshold_1']}"
                        min="0"
                        max="100"
                        required
                    >
                    <small>Users will receive a "warning" status when budget usage reaches this percentage</small>
                </div>

                <div class="form-group">
                    <label for="threshold_2">🔴 Critical Threshold (%):</label>
                    <input
                        type="number"
                        id="threshold_2"
                        name="threshold_2"
                        value="{thresholds['threshold_2']}"
                        min="0"
                        max="100"
                        required
                    >
                    <small>Users will receive a "critical" status when budget usage reaches this percentage</small>
                </div>

                <div style="margin-top: 30px;">
                    <button type="submit" class="btn">💾 Update Thresholds</button>
                    <a href="/dashboard" class="btn btn-secondary" style="text-decoration: none; display: inline-block;">← Back to Dashboard</a>
                </div>
            </form>
        </div>
    </body>
    </html>
    """)


@router.post("/budget-thresholds")
async def update_budget_thresholds(
    threshold_1: int = Form(...),
    threshold_2: int = Form(...),
    user: UserSession = Depends(require_admin)
):
    """
    Admin: Update global budget thresholds (POST).

    Updates both PostgreSQL and Redis cache for immediate effect.
    """
    from database import db_manager
    from fastapi import Form

    # Validate thresholds
    if not (0 <= threshold_1 < threshold_2 <= 100):
        raise HTTPException(
            status_code=400,
            detail="Invalid thresholds: threshold_1 must be < threshold_2, and both must be 0-100"
        )

    # Ensure database initialized
    if not db_manager.pool:
        await db_manager.initialize()

    try:
        # Update PostgreSQL
        async with db_manager.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE global_config
                SET
                    budget_warning_threshold_1 = $1,
                    budget_warning_threshold_2 = $2,
                    updated_at = NOW()
                """,
                threshold_1,
                threshold_2
            )

        # Update Redis cache for immediate effect (no need to wait for cache refresh)
        redis = await get_redis()
        await redis.set("global:budget_threshold_1", str(threshold_1))
        await redis.set("global:budget_threshold_2", str(threshold_2))
        # Set 1-hour expiration (will be refreshed from DB on expiry)
        await redis.expire("global:budget_threshold_1", 3600)
        await redis.expire("global:budget_threshold_2", 3600)

        logger.info(
            f"Budget thresholds updated: threshold_1={threshold_1}%, threshold_2={threshold_2}% "
            f"(by admin {user.user_id})"
        )

        # Redirect back to GET page with success message
        return RedirectResponse(url="/admin/budget-thresholds", status_code=303)

    except Exception as e:
        logger.error(f"Error updating budget thresholds: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to update budget thresholds: {str(e)}"
        )


# ============================================================================
# Agent Management APIs (for UC 1.2 and UC 1.5)
# ============================================================================

@router.get("/agents")
async def list_agents(
    request: Request,
    user: UserSession = Depends(require_admin),
):
    """Admin: List all agents with their policies"""
    from database import db_manager

    if not db_manager.pool:
        await db_manager.initialize()

    agents = await db_manager.get_all_agents()

    return {
        "agents": agents,
        "total_count": len(agents)
    }


@router.get("/agents/{agent_id}")
async def get_agent(
    agent_id: str,
    user: UserSession = Depends(require_admin),
):
    """Admin: Get agent details"""
    from database import db_manager

    if not db_manager.pool:
        await db_manager.initialize()

    agent = await db_manager.get_agent_by_id(agent_id)

    if not agent:
        raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found")

    return agent


@router.post("/agents")
async def create_agent(
    request: Request,
    agent_name: str = Form(...),
    agent_type: str = Form(...),
    description: str = Form(""),
    policy_id: int = Form(...),
    user: UserSession = Depends(require_admin),
):
    """
    Admin: Create a new agent

    Args:
        agent_name: Unique agent name (e.g., 'slack-bot')
        agent_type: 'internal_model_agent' or 'external_model_agent'
        description: Description of agent purpose
        policy_id: ID of usage policy to assign

    Use case:
        - UC 1.2: Create external model agent with BLOCK policy
        - UC 1.5: Create internal model agent with FALLBACK policy
    """
    from database import db_manager

    if not db_manager.pool:
        await db_manager.initialize()

    # Validate agent_type
    if agent_type not in ['internal_model_agent', 'external_model_agent']:
        raise HTTPException(
            status_code=400,
            detail="agent_type must be 'internal_model_agent' or 'external_model_agent'"
        )

    agent_id = await db_manager.create_agent(
        agent_name=agent_name,
        agent_type=agent_type,
        description=description,
        policy_id=policy_id
    )

    if not agent_id:
        raise HTTPException(status_code=500, detail="Failed to create agent")

    logger.info(
        f"Agent created by {user.user_id}: {agent_name} (type={agent_type}, id={agent_id})"
    )

    return {
        "message": f"✅ Agent '{agent_name}' created successfully",
        "details": {
            "agent_id": agent_id,
            "agent_name": agent_name,
            "agent_type": agent_type,
            "policy_id": policy_id,
            "created_by": user.user_id
        }
    }


@router.put("/agents/{agent_id}/policy")
async def update_agent_policy(
    agent_id: str,
    policy_id: int = Form(...),
    user: UserSession = Depends(require_admin),
):
    """
    Admin: Update agent's policy

    Use case:
        - UC 1.2 → UC 1.5: Switch from BLOCK to FALLBACK
        - Increase/decrease daily limits

    Note: After update, invalidate Redis caches for all users under this agent
    """
    from database import db_manager

    redis = await get_redis()

    if not db_manager.pool:
        await db_manager.initialize()

    # Update agent policy in PostgreSQL
    updated = await db_manager.update_agent_policy(agent_id, policy_id)

    if not updated:
        raise HTTPException(
            status_code=404,
            detail=f"Agent {agent_id} not found"
        )

    # Invalidate all policy caches for users under this agent
    # Pattern: policy:daily_limit:*
    cache_keys = []
    async for key in redis.scan_iter(match="policy:daily_limit:*"):
        cache_keys.append(key)

    deleted_count = 0
    if cache_keys:
        deleted_count = await redis.delete(*cache_keys)

    logger.info(
        f"Agent {agent_id} policy updated to policy_id={policy_id} by {user.user_id}. "
        f"Invalidated {deleted_count} policy caches."
    )

    return {
        "message": f"✅ Agent policy updated successfully",
        "details": {
            "agent_id": agent_id,
            "new_policy_id": policy_id,
            "updated_by": user.user_id,
            "cache_invalidated": deleted_count,
            "note": "New policy applies immediately on next request"
        }
    }


@router.post("/agents/{agent_id}/block")
async def block_agent(
    agent_id: str,
    reason: str = Form("Administrative action"),
    user: UserSession = Depends(require_admin),
):
    """
    Admin: Block agent (all users under this agent will be blocked)

    Use case:
        - Kill switch for entire agent (e.g., block all Slack bot requests)
        - Security incident response
    """
    from database import db_manager

    redis = await get_redis()

    if not db_manager.pool:
        await db_manager.initialize()

    # Block agent in PostgreSQL
    blocked = await db_manager.block_agent(agent_id)

    if not blocked:
        raise HTTPException(
            status_code=404,
            detail=f"Agent {agent_id} not found or already blocked"
        )

    # Invalidate all caches (policy and auth)
    policy_keys = []
    auth_keys = []

    async for key in redis.scan_iter(match="policy:daily_limit:*"):
        policy_keys.append(key)
    async for key in redis.scan_iter(match="auth:api_key:*"):
        auth_keys.append(key)

    deleted_policy = 0
    deleted_auth = 0

    if policy_keys:
        deleted_policy = await redis.delete(*policy_keys)
    if auth_keys:
        deleted_auth = await redis.delete(*auth_keys)

    logger.warning(
        f"🚨 AGENT KILL SWITCH: Agent {agent_id} blocked by admin {user.user_id}. "
        f"Reason: {reason}. Caches invalidated: policy={deleted_policy}, auth={deleted_auth}"
    )

    return {
        "message": f"✅ Agent {agent_id} blocked successfully",
        "details": {
            "agent_id": agent_id,
            "reason": reason,
            "blocked_by": user.user_id,
            "blocked_at": "immediate",
            "database_updated": True,
            "policy_cache_invalidated": deleted_policy,
            "auth_cache_invalidated": deleted_auth,
            "note": "All users under this agent will be denied access on next authentication"
        }
    }


# ============================================================================
# Policy Management APIs
# ============================================================================

@router.get("/policies")
async def list_policies(
    request: Request,
    user: UserSession = Depends(require_admin),
):
    """Admin: List all usage policies"""
    from database import db_manager

    if not db_manager.pool:
        await db_manager.initialize()

    policies = await db_manager.get_all_policies()

    return {
        "policies": policies,
        "total_count": len(policies)
    }


@router.get("/policies/{policy_id}")
async def get_policy(
    policy_id: int,
    user: UserSession = Depends(require_admin),
):
    """Admin: Get policy details"""
    from database import db_manager

    if not db_manager.pool:
        await db_manager.initialize()

    policy = await db_manager.get_policy_by_id(policy_id)

    if not policy:
        raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")

    return policy


@router.post("/policies")
async def create_policy(
    request: Request,
    policy_name: str = Form(...),
    daily_token_limit: int = Form(...),
    monthly_token_limit: int = Form(...),
    over_limit_action: str = Form(...),
    fallback_model: str = Form(None),
    user: UserSession = Depends(require_admin),
):
    """
    Admin: Create a new usage policy

    Args:
        policy_name: Unique policy name
        daily_token_limit: Daily token limit (0 = unlimited)
        monthly_token_limit: Monthly token limit
        over_limit_action: 'BLOCK' or 'FALLBACK'
        fallback_model: Model to fallback to (required if FALLBACK)
    """
    from database import db_manager

    if not db_manager.pool:
        await db_manager.initialize()

    # Validate over_limit_action
    if over_limit_action not in ['BLOCK', 'FALLBACK']:
        raise HTTPException(
            status_code=400,
            detail="over_limit_action must be 'BLOCK' or 'FALLBACK'"
        )

    # Validate fallback_model requirement
    if over_limit_action == 'FALLBACK' and not fallback_model:
        raise HTTPException(
            status_code=400,
            detail="fallback_model is required when over_limit_action is 'FALLBACK'"
        )

    policy_id = await db_manager.create_policy(
        policy_name=policy_name,
        daily_token_limit=daily_token_limit,
        monthly_token_limit=monthly_token_limit,
        over_limit_action=over_limit_action,
        fallback_model=fallback_model
    )

    if not policy_id:
        raise HTTPException(status_code=500, detail="Failed to create policy")

    logger.info(
        f"Policy created by {user.user_id}: {policy_name} (id={policy_id})"
    )

    return {
        "message": f"✅ Policy '{policy_name}' created successfully",
        "details": {
            "policy_id": policy_id,
            "policy_name": policy_name,
            "daily_token_limit": daily_token_limit,
            "over_limit_action": over_limit_action,
            "fallback_model": fallback_model,
            "created_by": user.user_id
        }
    }


@router.put("/policies/{policy_id}")
async def update_policy(
    policy_id: int,
    daily_token_limit: int = Form(...),
    monthly_token_limit: int = Form(...),
    over_limit_action: str = Form(...),
    fallback_model: str = Form(None),
    user: UserSession = Depends(require_admin),
):
    """
    Admin: Update policy

    Note: After update, invalidate all policy caches
    """
    from database import db_manager

    redis = await get_redis()

    if not db_manager.pool:
        await db_manager.initialize()

    # Validate
    if over_limit_action not in ['BLOCK', 'FALLBACK']:
        raise HTTPException(status_code=400, detail="Invalid over_limit_action")

    if over_limit_action == 'FALLBACK' and not fallback_model:
        raise HTTPException(status_code=400, detail="fallback_model required for FALLBACK")

    # Update in PostgreSQL
    updated = await db_manager.update_policy(
        policy_id=policy_id,
        daily_token_limit=daily_token_limit,
        monthly_token_limit=monthly_token_limit,
        over_limit_action=over_limit_action,
        fallback_model=fallback_model
    )

    if not updated:
        raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")

    # Invalidate all policy caches (affects all users/agents using this policy)
    cache_keys = []
    async for key in redis.scan_iter(match="policy:daily_limit:*"):
        cache_keys.append(key)

    deleted_count = 0
    if cache_keys:
        deleted_count = await redis.delete(*cache_keys)

    logger.info(
        f"Policy {policy_id} updated by {user.user_id}. "
        f"Invalidated {deleted_count} policy caches."
    )

    return {
        "message": f"✅ Policy {policy_id} updated successfully",
        "details": {
            "policy_id": policy_id,
            "updated_by": user.user_id,
            "cache_invalidated": deleted_count,
            "note": "New policy applies immediately on next request"
        }
    }


@router.delete("/policies/{policy_id}")
async def delete_policy(
    policy_id: int,
    user: UserSession = Depends(require_admin),
):
    """
    Admin: Delete policy

    Note: Will fail if policy is in use by agents/users
    """
    from database import db_manager

    if not db_manager.pool:
        await db_manager.initialize()

    deleted = await db_manager.delete_policy(policy_id)

    if not deleted:
        raise HTTPException(
            status_code=400,
            detail=f"Policy {policy_id} not found or in use by agents/users"
        )

    logger.info(f"Policy {policy_id} deleted by {user.user_id}")

    return {
        "message": f"✅ Policy {policy_id} deleted successfully",
        "details": {
            "policy_id": policy_id,
            "deleted_by": user.user_id
        }
    }


# ============================================================================
# User-Agent Management APIs
# ============================================================================

@router.post("/users/{user_id}/assign-agent")
async def assign_user_to_agent(
    user_id: str,
    agent_id: str = Form(...),
    user: UserSession = Depends(require_admin),
):
    """
    Admin: Assign user to an agent

    This updates the user's agent_id, so the user inherits agent's policy
    """
    from database import db_manager

    redis = await get_redis()

    if not db_manager.pool:
        await db_manager.initialize()

    # Update user's agent_id
    try:
        async with db_manager.pool.acquire() as conn:
            result = await conn.execute(
                """
                UPDATE users
                SET agent_id = $1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = $2
                """,
                agent_id,
                user_id,
                timeout=1.0
            )

            rows_affected = int(result.split()[-1]) if result else 0

            if rows_affected == 0:
                raise HTTPException(status_code=404, detail=f"User {user_id} not found")

    except Exception as e:
        logger.error(f"Error assigning user to agent: {e}")
        raise HTTPException(status_code=500, detail="Failed to assign agent")

    # Invalidate user's policy cache
    await redis.delete(f"policy:daily_limit:{user_id}")

    logger.info(f"User {user_id} assigned to agent {agent_id} by {user.user_id}")

    return {
        "message": f"✅ User assigned to agent successfully",
        "details": {
            "user_id": user_id,
            "agent_id": agent_id,
            "assigned_by": user.user_id,
            "cache_invalidated": True,
            "note": "User will inherit agent's policy on next request"
        }
    }


@router.get("/users/{user_id}/agent")
async def get_user_agent(
    user_id: str,
    user: UserSession = Depends(require_admin),
):
    """Admin: Get user's current agent"""
    from database import db_manager

    if not db_manager.pool:
        await db_manager.initialize()

    try:
        async with db_manager.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT
                    u.id as user_id,
                    u.username,
                    u.agent_id,
                    a.agent_name,
                    a.agent_type,
                    p.policy_name,
                    p.daily_token_limit,
                    p.over_limit_action
                FROM users u
                LEFT JOIN agents a ON u.agent_id = a.id
                LEFT JOIN usage_policies p ON a.policy_id = p.id
                WHERE u.id = $1
                """,
                user_id,
                timeout=0.1
            )

            if not row:
                raise HTTPException(status_code=404, detail=f"User {user_id} not found")

            return dict(row)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching user agent: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch user agent")


# ============================================================================
# Web UI Pages
# ============================================================================

@router.get("/agents-ui", response_class=HTMLResponse)
async def agents_management_page(
    request: Request,
    user: UserSession = Depends(require_admin),
):
    """Admin: Agents management page (Web UI)"""
    from database import db_manager

    if not db_manager.pool:
        await db_manager.initialize()

    # Fetch agents and policies
    agents = await db_manager.get_all_agents()
    policies = await db_manager.get_all_policies()

    # Build agents table HTML
    agents_rows = ""
    for agent in agents:
        status_badge = "🟢 Active" if agent.get("is_active") else "🔴 Blocked"
        type_badge = "💰 External" if agent.get("agent_type") == "external_model_agent" else "🏠 Internal"

        agents_rows += f"""
        <tr>
            <td>{agent.get('agent_name')}</td>
            <td>{type_badge}</td>
            <td>{agent.get('policy_name', 'N/A')}</td>
            <td>{agent.get('daily_token_limit', 0):,}</td>
            <td>{agent.get('over_limit_action', 'N/A')}</td>
            <td>{status_badge}</td>
            <td>
                <a href="/admin/agents/{agent.get('agent_id')}" class="btn-small">Details</a>
            </td>
        </tr>
        """

    # Build policy options for create form
    policy_options = ""
    for policy in policies:
        policy_options += f'<option value="{policy["policy_id"]}">{policy["policy_name"]} ({policy["over_limit_action"]})</option>'

    return HTMLResponse(f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Agent Management - LLM Gateway</title>
        <style>
            body {{ font-family: Arial, sans-serif; padding: 20px; background: #f5f5f5; }}
            .container {{ max-width: 1200px; margin: 0 auto; background: white; padding: 30px; border-radius: 8px; }}
            h1 {{ color: #333; }}
            table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
            th, td {{ padding: 12px; text-align: left; border-bottom: 1px solid #ddd; }}
            th {{ background: #f8f9fa; font-weight: bold; }}
            tr:hover {{ background: #f5f5f5; }}
            .btn {{ padding: 10px 20px; background: #007bff; color: white; border: none; border-radius: 5px; cursor: pointer; margin: 5px; text-decoration: none; display: inline-block; }}
            .btn:hover {{ background: #0056b3; }}
            .btn-small {{ padding: 5px 10px; font-size: 12px; background: #28a745; }}
            .btn-danger {{ background: #dc3545; }}
            .btn-danger:hover {{ background: #c82333; }}
            .card {{ background: #f8f9fa; padding: 20px; border-radius: 8px; margin: 20px 0; }}
            input, select {{ padding: 8px; margin: 5px; width: 200px; }}
            .form-group {{ margin: 15px 0; }}
            label {{ display: inline-block; width: 180px; font-weight: bold; }}
        </style>
    </head>
    <body>
        <div class="container">
            <h1>🤖 Agent Management</h1>

            <div class="card">
                <h2>➕ Create New Agent</h2>
                <form action="/admin/agents" method="POST">
                    <div class="form-group">
                        <label>Agent Name:</label>
                        <input type="text" name="agent_name" placeholder="e.g., customer-chatbot" required>
                    </div>

                    <div class="form-group">
                        <label>Agent Type:</label>
                        <select name="agent_type" required>
                            <option value="external_model_agent">💰 External Model Agent (BLOCK)</option>
                            <option value="internal_model_agent">🏠 Internal Model Agent (FALLBACK)</option>
                        </select>
                    </div>

                    <div class="form-group">
                        <label>Policy:</label>
                        <select name="policy_id" required>
                            {policy_options}
                        </select>
                    </div>

                    <div class="form-group">
                        <label>Description:</label>
                        <input type="text" name="description" placeholder="Purpose of this agent">
                    </div>

                    <button type="submit" class="btn">Create Agent</button>
                </form>
            </div>

            <h2>📋 All Agents</h2>
            <table>
                <thead>
                    <tr>
                        <th>Agent Name</th>
                        <th>Type</th>
                        <th>Policy</th>
                        <th>Daily Limit</th>
                        <th>Over-Limit Action</th>
                        <th>Status</th>
                        <th>Actions</th>
                    </tr>
                </thead>
                <tbody>
                    {agents_rows}
                </tbody>
            </table>

            <a href="/dashboard" class="btn">Back to Dashboard</a>
            <a href="/admin/policies-ui" class="btn" style="background: #6f42c1;">Manage Policies</a>
        </div>
    </body>
    </html>
    """)


@router.get("/policies-ui", response_class=HTMLResponse)
async def policies_management_page(
    request: Request,
    user: UserSession = Depends(require_admin),
):
    """Admin: Policies management page (Web UI)"""
    from database import db_manager

    if not db_manager.pool:
        await db_manager.initialize()

    policies = await db_manager.get_all_policies()

    # Build policies table HTML
    policies_rows = ""
    for policy in policies:
        action_badge = "🚫 BLOCK" if policy.get("over_limit_action") == "BLOCK" else "🔄 FALLBACK"
        fallback_text = policy.get("fallback_model") or "N/A"

        policies_rows += f"""
        <tr>
            <td>{policy.get('policy_name')}</td>
            <td>{policy.get('daily_token_limit', 0):,}</td>
            <td>{policy.get('monthly_token_limit', 0):,}</td>
            <td>{action_badge}</td>
            <td>{fallback_text}</td>
            <td>
                <a href="/admin/policies/{policy.get('policy_id')}" class="btn-small">Details</a>
            </td>
        </tr>
        """

    return HTMLResponse(f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Policy Management - LLM Gateway</title>
        <style>
            body {{ font-family: Arial, sans-serif; padding: 20px; background: #f5f5f5; }}
            .container {{ max-width: 1200px; margin: 0 auto; background: white; padding: 30px; border-radius: 8px; }}
            h1 {{ color: #333; }}
            table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
            th, td {{ padding: 12px; text-align: left; border-bottom: 1px solid #ddd; }}
            th {{ background: #f8f9fa; font-weight: bold; }}
            tr:hover {{ background: #f5f5f5; }}
            .btn {{ padding: 10px 20px; background: #007bff; color: white; border: none; border-radius: 5px; cursor: pointer; margin: 5px; text-decoration: none; display: inline-block; }}
            .btn:hover {{ background: #0056b3; }}
            .btn-small {{ padding: 5px 10px; font-size: 12px; background: #28a745; }}
            .card {{ background: #f8f9fa; padding: 20px; border-radius: 8px; margin: 20px 0; }}
            input {{ padding: 8px; margin: 5px; width: 200px; }}
            select {{ padding: 8px; margin: 5px; width: 220px; }}
            .form-group {{ margin: 15px 0; }}
            label {{ display: inline-block; width: 180px; font-weight: bold; }}
            .info {{ background: #d1ecf1; border-left: 4px solid #0c5460; padding: 10px; margin: 10px 0; }}
        </style>
    </head>
    <body>
        <div class="container">
            <h1>⚙️ Usage Policy Management</h1>

            <div class="info">
                <strong>💡 Policy Types:</strong><br>
                • <strong>BLOCK</strong>: Stop requests immediately when limit exceeded (for external paid models)<br>
                • <strong>FALLBACK</strong>: Switch to cheaper model when limit exceeded (for internal models)
            </div>

            <div class="card">
                <h2>➕ Create New Policy</h2>
                <form action="/admin/policies" method="POST">
                    <div class="form-group">
                        <label>Policy Name:</label>
                        <input type="text" name="policy_name" placeholder="e.g., prod_external_moderate" required>
                    </div>

                    <div class="form-group">
                        <label>Daily Token Limit:</label>
                        <input type="number" name="daily_token_limit" value="1000000" required>
                    </div>

                    <div class="form-group">
                        <label>Monthly Token Limit:</label>
                        <input type="number" name="monthly_token_limit" value="30000000" required>
                    </div>

                    <div class="form-group">
                        <label>Over-Limit Action:</label>
                        <select name="over_limit_action" id="action" onchange="toggleFallback()" required>
                            <option value="BLOCK">🚫 BLOCK (Hard Stop)</option>
                            <option value="FALLBACK">🔄 FALLBACK (Switch Model)</option>
                        </select>
                    </div>

                    <div class="form-group" id="fallback-group" style="display: none;">
                        <label>Fallback Model:</label>
                        <input type="text" name="fallback_model" id="fallback_model" placeholder="e.g., llama-3-8b">
                    </div>

                    <button type="submit" class="btn">Create Policy</button>
                </form>
            </div>

            <h2>📋 All Policies</h2>
            <table>
                <thead>
                    <tr>
                        <th>Policy Name</th>
                        <th>Daily Limit</th>
                        <th>Monthly Limit</th>
                        <th>Over-Limit Action</th>
                        <th>Fallback Model</th>
                        <th>Actions</th>
                    </tr>
                </thead>
                <tbody>
                    {policies_rows}
                </tbody>
            </table>

            <a href="/dashboard" class="btn">Back to Dashboard</a>
            <a href="/admin/agents-ui" class="btn" style="background: #28a745;">Manage Agents</a>
        </div>

        <script>
            function toggleFallback() {{
                const action = document.getElementById('action').value;
                const fallbackGroup = document.getElementById('fallback-group');
                const fallbackInput = document.getElementById('fallback_model');

                if (action === 'FALLBACK') {{
                    fallbackGroup.style.display = 'block';
                    fallbackInput.required = true;
                }} else {{
                    fallbackGroup.style.display = 'none';
                    fallbackInput.required = false;
                }}
            }}
        </script>
    </body>
    </html>
    """)


# ============================================================================
# TEAM MANAGEMENT APIs (Team-based Token Management and Permissions)
# ============================================================================

@router.get("/teams")
async def get_all_teams(
    user: UserSession = Depends(require_admin),
):
    """Admin: Get all teams with policy and member count"""
    try:
        teams = await db_manager.get_all_teams()
        return {"teams": teams}
    except Exception as e:
        logger.error(f"Error fetching teams: {e}")
        raise HTTPException(500, detail="Failed to fetch teams")


@router.post("/teams")
async def create_team(
    team_name: str = Form(...),
    description: str = Form(""),
    policy_id: int = Form(None),
    allowed_models: str = Form("[]"),  # JSON array as string
    allowed_routes: str = Form("[]"),  # JSON array as string
    user: UserSession = Depends(require_admin),
):
    """Admin: Create a new team"""
    try:
        # Parse JSON arrays
        import json
        models_list = json.loads(allowed_models) if allowed_models else []
        routes_list = json.loads(allowed_routes) if allowed_routes else []

        team_id = await db_manager.create_team(
            team_name=team_name,
            description=description,
            policy_id=policy_id if policy_id else None,
            allowed_models=models_list,
            allowed_routes=routes_list
        )

        if team_id:
            return RedirectResponse(url="/admin/teams-ui?success=created", status_code=303)
        else:
            raise HTTPException(400, detail="Failed to create team (duplicate name?)")

    except json.JSONDecodeError:
        raise HTTPException(400, detail="Invalid JSON format for allowed_models or allowed_routes")
    except Exception as e:
        logger.error(f"Error creating team: {e}")
        raise HTTPException(500, detail=f"Failed to create team: {str(e)}")


@router.put("/teams/{team_id}")
async def update_team(
    team_id: str,
    description: str = Form(None),
    policy_id: int = Form(None),
    allowed_models: str = Form(None),
    allowed_routes: str = Form(None),
    user: UserSession = Depends(require_admin),
):
    """Admin: Update team information"""
    try:
        import json

        # Parse JSON if provided
        models_list = json.loads(allowed_models) if allowed_models else None
        routes_list = json.loads(allowed_routes) if allowed_routes else None

        success = await db_manager.update_team(
            team_id=team_id,
            description=description,
            policy_id=policy_id,
            allowed_models=models_list,
            allowed_routes=routes_list
        )

        if success:
            return {"message": "Team updated successfully"}
        else:
            raise HTTPException(404, detail="Team not found")

    except Exception as e:
        logger.error(f"Error updating team {team_id}: {e}")
        raise HTTPException(500, detail=f"Failed to update team: {str(e)}")


@router.delete("/teams/{team_id}")
async def delete_team(
    team_id: str,
    user: UserSession = Depends(require_admin),
):
    """Admin: Delete team (removes all members from team)"""
    try:
        success = await db_manager.delete_team(team_id)

        if success:
            return {"message": "Team deleted successfully"}
        else:
            raise HTTPException(404, detail="Team not found")

    except Exception as e:
        logger.error(f"Error deleting team {team_id}: {e}")
        raise HTTPException(500, detail=f"Failed to delete team: {str(e)}")


@router.get("/teams/{team_id}/members")
async def get_team_members(
    team_id: str,
    user: UserSession = Depends(require_admin),
):
    """Admin: Get all members of a team"""
    try:
        members = await db_manager.get_team_members(team_id)
        return {"members": members}
    except Exception as e:
        logger.error(f"Error fetching team members for {team_id}: {e}")
        raise HTTPException(500, detail="Failed to fetch team members")


@router.post("/teams/{team_id}/members")
async def add_user_to_team(
    team_id: str,
    user_id: str = Form(...),
    role: str = Form("user"),
    admin_user: UserSession = Depends(require_admin),
):
    """Admin: Add user to team with specified role"""
    try:
        # Validate role
        if role not in ["user", "team_admin", "sys_admin"]:
            raise HTTPException(400, detail="Invalid role. Must be user, team_admin, or sys_admin")

        success = await db_manager.add_user_to_team(
            user_id=user_id,
            team_id=team_id,
            role=role
        )

        if success:
            return {"message": f"User {user_id} added to team with role {role}"}
        else:
            raise HTTPException(404, detail="User not found")

    except Exception as e:
        logger.error(f"Error adding user {user_id} to team {team_id}: {e}")
        raise HTTPException(500, detail=f"Failed to add user to team: {str(e)}")


@router.delete("/teams/{team_id}/members/{user_id}")
async def remove_user_from_team(
    team_id: str,
    user_id: str,
    user: UserSession = Depends(require_admin),
):
    """Admin: Remove user from team"""
    try:
        success = await db_manager.remove_user_from_team(user_id)

        if success:
            return {"message": f"User {user_id} removed from team"}
        else:
            raise HTTPException(404, detail="User not found")

    except Exception as e:
        logger.error(f"Error removing user {user_id} from team: {e}")
        raise HTTPException(500, detail=f"Failed to remove user from team: {str(e)}")


# ============================================================================
# TEAM MANAGEMENT WEB UI
# ============================================================================

@router.get("/teams-ui")
async def teams_ui(
    request: Request,
    user: UserSession = Depends(require_admin),
):
    """Admin: Team management web interface"""
    try:
        # Fetch all teams
        teams = await db_manager.get_all_teams()

        # Fetch all policies for dropdown
        policies = await db_manager.get_all_policies()

        # Build teams table rows
        teams_rows = ""
        for team in teams:
            team_id = team.get("team_id")
            team_name = team.get("team_name", "Unknown")
            description = team.get("description", "")
            policy_name = team.get("policy_name", "No Policy")
            daily_limit = team.get("daily_token_limit", 0)
            member_count = team.get("member_count", 0)
            is_active = team.get("is_active", True)
            allowed_models = team.get("allowed_models", [])
            allowed_routes = team.get("allowed_routes", [])

            # Format allowed models
            if isinstance(allowed_models, list) and len(allowed_models) > 0:
                models_str = ", ".join(allowed_models[:3])
                if len(allowed_models) > 3:
                    models_str += f" +{len(allowed_models) - 3} more"
            else:
                models_str = "All models"

            # Format allowed routes
            if isinstance(allowed_routes, list) and len(allowed_routes) > 0:
                routes_str = ", ".join(allowed_routes[:2])
                if len(allowed_routes) > 2:
                    routes_str += f" +{len(allowed_routes) - 2} more"
            else:
                routes_str = "All routes"

            status_badge = "✅ Active" if is_active else "⛔ Inactive"

            teams_rows += f"""
            <tr>
                <td><strong>{team_name}</strong></td>
                <td>{description}</td>
                <td>{member_count}</td>
                <td>{policy_name}<br><small>{daily_limit:,} tokens/day</small></td>
                <td><small>{models_str}</small></td>
                <td><small>{routes_str}</small></td>
                <td>{status_badge}</td>
                <td>
                    <a href="/admin/teams/{team_id}/members" class="btn-small">👥 Members</a>
                </td>
            </tr>
            """

        # Build policy options
        policy_options = '<option value="">No Policy (Inherit from User/Agent)</option>'
        for policy in policies:
            policy_id = policy.get("policy_id")
            policy_name = policy.get("policy_name")
            daily_limit = policy.get("daily_token_limit", 0)
            policy_options += f'<option value="{policy_id}">{policy_name} ({daily_limit:,} tokens/day)</option>'

    except Exception as e:
        logger.error(f"Error loading teams UI: {e}")
        teams_rows = f'<tr><td colspan="8">Error loading teams: {str(e)}</td></tr>'
        policy_options = ""

    return HTMLResponse(f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Team Management - Enterprise LLM Gateway</title>
        <style>
            body {{ font-family: Arial, sans-serif; padding: 20px; background: #f5f5f5; }}
            .container {{ max-width: 1400px; margin: 0 auto; }}
            h1 {{ color: #333; }}
            table {{ width: 100%; border-collapse: collapse; margin: 20px 0; background: white; }}
            th, td {{ padding: 12px; text-align: left; border-bottom: 1px solid #ddd; }}
            th {{ background: #f8f9fa; font-weight: bold; }}
            tr:hover {{ background: #f5f5f5; }}
            .btn {{ padding: 10px 20px; background: #007bff; color: white; border: none; border-radius: 5px; cursor: pointer; margin: 5px; text-decoration: none; display: inline-block; }}
            .btn:hover {{ background: #0056b3; }}
            .btn-small {{ padding: 5px 10px; font-size: 12px; background: #28a745; color: white; text-decoration: none; border-radius: 3px; }}
            .card {{ background: white; padding: 20px; border-radius: 8px; margin: 20px 0; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }}
            input, select, textarea {{ padding: 8px; margin: 5px; width: 300px; border: 1px solid #ddd; border-radius: 4px; }}
            textarea {{ height: 60px; resize: vertical; }}
            .form-group {{ margin: 15px 0; }}
            label {{ display: inline-block; width: 180px; font-weight: bold; }}
            .info {{ background: #d1ecf1; border-left: 4px solid #0c5460; padding: 15px; margin: 15px 0; border-radius: 4px; }}
            .json-input {{ font-family: monospace; font-size: 12px; }}
        </style>
    </head>
    <body>
        <div class="container">
            <h1>👥 Team Management</h1>

            <div class="info">
                <strong>💡 Team-based Management:</strong><br>
                • <strong>Token Limits</strong>: Assign policies to teams for centralized quota management<br>
                • <strong>Model Permissions</strong>: Restrict which models team members can use<br>
                • <strong>Route Permissions</strong>: Control which API endpoints teams can access<br>
                • <strong>Roles</strong>: user (default), team_admin (manage team), sys_admin (full access)
            </div>

            <div class="card">
                <h2>➕ Create New Team</h2>
                <form action="/admin/teams" method="POST">
                    <div class="form-group">
                        <label>Team Name:</label>
                        <input type="text" name="team_name" placeholder="e.g., Engineering" required>
                    </div>

                    <div class="form-group">
                        <label>Description:</label>
                        <textarea name="description" placeholder="Team description"></textarea>
                    </div>

                    <div class="form-group">
                        <label>Usage Policy:</label>
                        <select name="policy_id">
                            {policy_options}
                        </select>
                    </div>

                    <div class="form-group">
                        <label>Allowed Models:</label>
                        <input type="text" name="allowed_models" class="json-input"
                               placeholder='["claude-3-5-sonnet-20241022", "llama-3-70b"]' value="[]">
                        <br><small style="margin-left: 186px;">JSON array. Empty [] = all models allowed</small>
                    </div>

                    <div class="form-group">
                        <label>Allowed Routes:</label>
                        <input type="text" name="allowed_routes" class="json-input"
                               placeholder='["/v1/chat/completions", "/v1/embeddings"]' value="[]">
                        <br><small style="margin-left: 186px;">JSON array. Empty [] = all routes allowed</small>
                    </div>

                    <button type="submit" class="btn">Create Team</button>
                </form>
            </div>

            <h2>📋 All Teams</h2>
            <table>
                <thead>
                    <tr>
                        <th>Team Name</th>
                        <th>Description</th>
                        <th>Members</th>
                        <th>Policy</th>
                        <th>Allowed Models</th>
                        <th>Allowed Routes</th>
                        <th>Status</th>
                        <th>Actions</th>
                    </tr>
                </thead>
                <tbody>
                    {teams_rows}
                </tbody>
            </table>

            <a href="/dashboard" class="btn">Back to Dashboard</a>
            <a href="/admin/policies-ui" class="btn" style="background: #6c757d;">Manage Policies</a>
            <a href="/admin/agents-ui" class="btn" style="background: #28a745;">Manage Agents</a>
        </div>
    </body>
    </html>
    """)


# ============================================================================
# TIME-BASED POLICY SCHEDULING (P2 Feature)
# ============================================================================

@router.post("/agents/{agent_id}/schedule")
async def set_agent_schedule(
    agent_id: str,
    schedule_json: str = Form(...),
    user: UserSession = Depends(require_admin),
):
    """
    Admin: Set time-based policy schedule for an agent (P2 Feature)

    Allows dynamic policy changes based on time of day.

    Example schedule:
    {
        "rules": [
            {
                "name": "Business Hours",
                "start_hour": 9,
                "end_hour": 18,
                "mode": "FALLBACK",
                "fallback_model": "llama-3-8b",
                "description": "Peak hours - use internal model"
            },
            {
                "name": "Off Hours",
                "start_hour": 18,
                "end_hour": 9,
                "mode": "ALLOW",
                "description": "Off-peak - allow any model"
            }
        ]
    }

    Schedule is stored in Redis with key: policy:schedule:agent:{agent_id}
    """
    redis = await get_redis()

    try:
        # Validate JSON
        schedule_config = json.loads(schedule_json)
        rules = schedule_config.get("rules", [])

        if not rules:
            raise HTTPException(400, detail="Schedule must contain at least one rule")

        # Validate each rule
        for rule in rules:
            if "start_hour" not in rule or "end_hour" not in rule:
                raise HTTPException(400, detail="Each rule must have start_hour and end_hour")

            start = rule["start_hour"]
            end = rule["end_hour"]

            if not (0 <= start <= 23) or not (0 <= end <= 23):
                raise HTTPException(400, detail="Hours must be between 0 and 23")

        # Store in Redis
        schedule_key = f"policy:schedule:agent:{agent_id}"
        await redis.set(schedule_key, schedule_json)

        logger.info(
            f"Agent {agent_id} schedule updated by {user.user_id}. "
            f"Rules: {len(rules)}"
        )

        return {
            "message": f"✅ Schedule set for agent {agent_id}",
            "details": {
                "agent_id": agent_id,
                "rules_count": len(rules),
                "schedule_key": schedule_key,
                "set_by": user.user_id,
                "note": "Schedule will apply on next request"
            }
        }

    except json.JSONDecodeError as e:
        raise HTTPException(400, detail=f"Invalid JSON: {str(e)}")
    except Exception as e:
        logger.error(f"Error setting agent schedule: {e}")
        raise HTTPException(500, detail=f"Failed to set schedule: {str(e)}")


@router.get("/agents/{agent_id}/schedule")
async def get_agent_schedule(
    agent_id: str,
    user: UserSession = Depends(require_admin),
):
    """Admin: Get agent's time-based schedule"""
    redis = await get_redis()

    schedule_key = f"policy:schedule:agent:{agent_id}"
    schedule_json = await redis.get(schedule_key)

    if not schedule_json:
        return {
            "agent_id": agent_id,
            "schedule": None,
            "note": "No schedule configured (uses base policy)"
        }

    try:
        schedule_config = json.loads(schedule_json)
        return {
            "agent_id": agent_id,
            "schedule": schedule_config,
            "schedule_key": schedule_key
        }
    except json.JSONDecodeError:
        raise HTTPException(500, detail="Corrupted schedule data in Redis")


@router.delete("/agents/{agent_id}/schedule")
async def delete_agent_schedule(
    agent_id: str,
    user: UserSession = Depends(require_admin),
):
    """Admin: Delete agent's time-based schedule (revert to base policy)"""
    redis = await get_redis()

    schedule_key = f"policy:schedule:agent:{agent_id}"
    deleted = await redis.delete(schedule_key)

    if deleted:
        logger.info(f"Agent {agent_id} schedule deleted by {user.user_id}")
        return {
            "message": f"✅ Schedule removed for agent {agent_id}",
            "details": {
                "agent_id": agent_id,
                "deleted_by": user.user_id,
                "note": "Agent now uses base policy only"
            }
        }
    else:
        raise HTTPException(404, detail="No schedule found for this agent")


@router.post("/teams/{team_id}/schedule")
async def set_team_schedule(
    team_id: str,
    schedule_json: str = Form(...),
    user: UserSession = Depends(require_admin),
):
    """
    Admin: Set time-based policy schedule for a team (P2 Feature)

    Similar to agent schedule but applies to all team members
    """
    redis = await get_redis()

    try:
        # Validate JSON
        schedule_config = json.loads(schedule_json)
        rules = schedule_config.get("rules", [])

        if not rules:
            raise HTTPException(400, detail="Schedule must contain at least one rule")

        # Validate each rule
        for rule in rules:
            if "start_hour" not in rule or "end_hour" not in rule:
                raise HTTPException(400, detail="Each rule must have start_hour and end_hour")

            start = rule["start_hour"]
            end = rule["end_hour"]

            if not (0 <= start <= 23) or not (0 <= end <= 23):
                raise HTTPException(400, detail="Hours must be between 0 and 23")

        # Store in Redis
        schedule_key = f"policy:schedule:team:{team_id}"
        await redis.set(schedule_key, schedule_json)

        logger.info(
            f"Team {team_id} schedule updated by {user.user_id}. "
            f"Rules: {len(rules)}"
        )

        return {
            "message": f"✅ Schedule set for team {team_id}",
            "details": {
                "team_id": team_id,
                "rules_count": len(rules),
                "schedule_key": schedule_key,
                "set_by": user.user_id,
                "note": "Schedule will apply on next request for all team members"
            }
        }

    except json.JSONDecodeError as e:
        raise HTTPException(400, detail=f"Invalid JSON: {str(e)}")
    except Exception as e:
        logger.error(f"Error setting team schedule: {e}")
        raise HTTPException(500, detail=f"Failed to set schedule: {str(e)}")


@router.get("/teams/{team_id}/schedule")
async def get_team_schedule(
    team_id: str,
    user: UserSession = Depends(require_admin),
):
    """Admin: Get team's time-based schedule"""
    redis = await get_redis()

    schedule_key = f"policy:schedule:team:{team_id}"
    schedule_json = await redis.get(schedule_key)

    if not schedule_json:
        return {
            "team_id": team_id,
            "schedule": None,
            "note": "No schedule configured (uses base policy)"
        }

    try:
        schedule_config = json.loads(schedule_json)
        return {
            "team_id": team_id,
            "schedule": schedule_config,
            "schedule_key": schedule_key
        }
    except json.JSONDecodeError:
        raise HTTPException(500, detail="Corrupted schedule data in Redis")


@router.delete("/teams/{team_id}/schedule")
async def delete_team_schedule(
    team_id: str,
    user: UserSession = Depends(require_admin),
):
    """Admin: Delete team's time-based schedule (revert to base policy)"""
    redis = await get_redis()

    schedule_key = f"policy:schedule:team:{team_id}"
    deleted = await redis.delete(schedule_key)

    if deleted:
        logger.info(f"Team {team_id} schedule deleted by {user.user_id}")
        return {
            "message": f"✅ Schedule removed for team {team_id}",
            "details": {
                "team_id": team_id,
                "deleted_by": user.user_id,
                "note": "Team now uses base policy only"
            }
        }
    else:
        raise HTTPException(404, detail="No schedule found for this team")
