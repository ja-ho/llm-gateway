"""Authentication routes (SSO login/logout)"""

import secrets
import logging
from fastapi import APIRouter, Request, Depends, HTTPException, status
from fastapi.responses import RedirectResponse, HTMLResponse, JSONResponse
import redis.asyncio as aioredis

from auth_service.config import settings
from auth_service.services import SessionService, SSOService
from auth_service.services.database_client import db_client as db_manager
from auth_service.utils import get_redis
from auth_service.dependencies import get_session_cookie, get_session_service
from auth_service.jwt_generator import get_jwt_generator

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["authentication"])


@router.get("/sso-redirect")
async def sso_redirect(
    redis: aioredis.Redis = Depends(get_redis),
    session_service: SessionService = Depends(get_session_service),
):
    """Redirect to SSO login page or auto-login (mock mode)"""

    sso_service = SSOService()

    if sso_service.mock_mode:
        # Mock SSO: auto-login as test user
        user_data = sso_service.get_mock_user()
        user_id = user_data["user_id"]

        # Auto-provision user in database (creates group if needed)
        db_user_id = await db_manager.auto_provision_user(
            user_id=user_id,
            email=user_data["email"],
            name=user_data["name"],
            group_name=user_data.get("team_name"),
            role=user_data.get("role", "user"),
            username=user_data.get("username", user_id)
        )

        if not db_user_id:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to provision user"
            )

        # Fetch fresh user info from DB (to get group_id)
        db_user = await db_manager.get_user_policy(db_user_id)

        # Determine JWT expiry based on role (security-based)
        role = db_user.get("role", "user")
        expiry_map = {
            "sys_admin": 4,      # System admin: 4 hours (more secure)
            "team_admin": 12,    # Team admin: 12 hours
            "user": 24,          # Regular user: 24 hours (default)
            "automation": 720,   # Automation/bot: 30 days
        }
        expiry_hours = expiry_map.get(role, 24)

        # Generate enriched JWT with role-based expiry
        jwt_gen = get_jwt_generator()
        enriched_jwt = jwt_gen.generate_token(
            user_id=user_id,
            email=user_data["email"],
            name=user_data["name"],
            group_id=db_user.get("group_id"),  # int (BIGINT) or None
            group_name=db_user.get("group_name"),
            role=role,
            allowed_models=db_user.get("allowed_models"),
            expiry_hours=expiry_hours
        )

        logger.info(f"JWT generated for user={user_id}, role={role}, expiry={expiry_hours}h")

        # Store JWT in session data
        user_data["jwt"] = enriched_jwt
        user_data["group_id"] = db_user.get("group_id")
        user_data["group_name"] = db_user.get("group_name")

        # Create session
        session_id = await session_service.create_session(user_data)

        response = RedirectResponse(url="/dashboard", status_code=status.HTTP_303_SEE_OTHER)

        # Set cookies based on mode
        if session_service.stateless_mode:
            # Stateless mode: Store JWT in cookie
            response.set_cookie(
                key="jwt_token",
                value=enriched_jwt,
                max_age=expiry_hours * 3600,  # Match JWT expiry
                httponly=True,
                samesite="lax",
                secure=False,  # Set to True in production with HTTPS
            )
            logger.info(f"Stateless login: JWT cookie set for user={user_id}")
        else:
            # Redis mode: Store session ID in cookie
            response.set_cookie(
                key="session_id",
                value=session_id,
                max_age=settings.session_ttl,
                httponly=True,
                samesite="lax",
            )
            logger.info(f"Redis login: Session cookie set for user={user_id}")

        return response

    # Real SSO: redirect to OIDC authorize endpoint
    if not settings.sso_authorize_url:
        raise HTTPException(status_code=500, detail="SSO not configured")

    # Stateless mode: Skip Redis CSRF token storage
    if redis is None:
        raise HTTPException(status_code=500, detail="Real SSO requires Redis for CSRF protection")

    state = secrets.token_urlsafe(32)
    # Store state in Redis for CSRF protection
    await redis.setex(f"oauth_state:{state}", 600, "1")

    auth_url = sso_service.build_authorize_url(state)
    return RedirectResponse(url=auth_url)


@router.get("/callback")
@router.post("/callback")
async def sso_callback(
    code: str = "",
    state: str = "",
    redis: aioredis.Redis = Depends(get_redis),
    session_service: SessionService = Depends(get_session_service),
):
    """Handle SSO callback"""

    sso_service = SSOService()

    if sso_service.mock_mode:
        return RedirectResponse(url="/dashboard")

    # Verify state (CSRF protection)
    state_valid = await redis.get(f"oauth_state:{state}")
    if not state_valid:
        raise HTTPException(status_code=400, detail="Invalid state")

    await redis.delete(f"oauth_state:{state}")

    try:
        # Exchange code for token
        tokens = await sso_service.exchange_code_for_token(code)

        # Get user info
        userinfo = await sso_service.get_user_info(tokens["access_token"])

        # Extract user data (includes team and role from OIDC claims)
        user_data = sso_service.extract_user_data(userinfo)

        # Auto-provision user in database (creates group if needed, assigns role)
        user_id = user_data["user_id"]
        db_user_id = await db_manager.auto_provision_user(
            user_id=user_id,
            email=user_data["email"],
            name=user_data["name"],
            group_name=user_data.get("team_name"),
            role=user_data.get("role", "user"),
            username=user_data.get("username", user_id)
        )

        if not db_user_id:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to provision user"
            )

        # Fetch fresh user info from DB (to get group_id)
        db_user = await db_manager.get_user_policy(db_user_id)

        # Determine JWT expiry based on role (security-based)
        role = db_user.get("role", "user")
        expiry_map = {
            "sys_admin": 4,      # System admin: 4 hours (more secure)
            "team_admin": 12,    # Team admin: 12 hours
            "user": 24,          # Regular user: 24 hours (default)
            "automation": 720,   # Automation/bot: 30 days
        }
        expiry_hours = expiry_map.get(role, 24)

        # Generate enriched JWT with group_id and role
        jwt_gen = get_jwt_generator()

        # Check if external SSO already provided ID token
        id_token = tokens.get("id_token")
        if id_token:
            # Enrich external JWT
            import jwt as pyjwt
            external_payload = pyjwt.decode(id_token, options={"verify_signature": False})
            enriched_jwt = jwt_gen.enrich_external_jwt(
                external_payload=external_payload,
                group_id=db_user.get("group_id"),  # int (BIGINT) or None
                group_name=db_user.get("group_name"),
                role=role,
                allowed_models=db_user.get("allowed_models"),
                expiry_hours=expiry_hours
            )
        else:
            # Generate new JWT
            enriched_jwt = jwt_gen.generate_token(
                user_id=user_id,
                email=user_data["email"],
                name=user_data["name"],
                group_id=db_user.get("group_id"),  # int (BIGINT) or None
                group_name=db_user.get("group_name"),
                role=role,
                allowed_models=db_user.get("allowed_models"),
                expiry_hours=expiry_hours
            )

        logger.info(f"JWT generated for user={user_id}, role={role}, expiry={expiry_hours}h")

        # Store JWT in session data
        user_data["jwt"] = enriched_jwt
        user_data["group_id"] = db_user.get("group_id")
        user_data["group_name"] = db_user.get("group_name")

        # Create session
        session_id = await session_service.create_session(user_data)

        response = RedirectResponse(url="/dashboard", status_code=status.HTTP_303_SEE_OTHER)

        # Set cookies based on mode
        if session_service.stateless_mode:
            # Stateless mode: Store JWT in cookie
            response.set_cookie(
                key="jwt_token",
                value=enriched_jwt,
                max_age=expiry_hours * 3600,  # Match JWT expiry
                httponly=True,
                samesite="lax",
                secure=False,  # Set to True in production with HTTPS
            )
            logger.info(f"Stateless callback: JWT cookie set for user={user_id}")
        else:
            # Redis mode: Store session ID in cookie
            response.set_cookie(
                key="session_id",
                value=session_id,
                max_age=settings.session_ttl,
                httponly=True,
                samesite="lax",
            )
            logger.info(f"Redis callback: Session cookie set for user={user_id}")

        return response

    except Exception as e:
        logger.error(f"SSO callback error: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Authentication failed. Please try again."
        )


@router.get("/logout")
async def logout(
    request: Request,
    session_service: SessionService = Depends(get_session_service),
):
    """Logout user"""
    session_id = get_session_cookie(request)
    if session_id:
        await session_service.delete_session(session_id)

    response = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    response.delete_cookie("session_id")
    response.delete_cookie("jwt_token")  # Also delete JWT cookie (stateless mode)
    return response
