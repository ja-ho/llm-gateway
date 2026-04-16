"""FastAPI dependencies for request handling"""

import logging
from typing import Optional
from fastapi import Request, HTTPException, status, Depends

try:
    import redis.asyncio as aioredis
    REDIS_AVAILABLE = True
except ImportError:
    REDIS_AVAILABLE = False
    aioredis = None

from auth_service.models import UserSession
from auth_service.services import SessionService, LiteLLMClient
from auth_service.services.database_client import db_client, DatabaseClient
from auth_service.utils import get_redis

logger = logging.getLogger(__name__)


def get_session_cookie(request: Request) -> Optional[str]:
    """Extract session ID from cookie"""
    return request.cookies.get("session_id")


async def get_session_service(redis: Optional[aioredis.Redis] = Depends(get_redis)) -> SessionService:
    """
    Get SessionService instance

    Note: Redis is optional. If Redis is not available, sessions will use
    JWT cookies (stateless mode).
    """
    return SessionService(redis)


async def get_litellm_client() -> LiteLLMClient:
    """Get LiteLLMClient instance (DEPRECATED - use get_database_client)"""
    return LiteLLMClient()


async def get_database_client() -> DatabaseClient:
    """Get DatabaseClient instance for direct PostgreSQL access"""
    return db_client


async def get_current_user(
    request: Request,
    session_service: SessionService = Depends(get_session_service),
) -> UserSession:
    """
    Dependency: Get current authenticated user

    Supports two modes:
    1. Redis mode: Session ID in cookie → Redis lookup
    2. Stateless mode: JWT token in cookie → Direct decode

    Raises:
        HTTPException: 401 if not authenticated or session invalid
    """
    # Try Redis session first (if available)
    if not session_service.stateless_mode:
        session_id = get_session_cookie(request)
        if session_id:
            session = await session_service.get_session(session_id)
            if session:
                return session

    # Fallback: Try JWT cookie (stateless mode)
    jwt_token = request.cookies.get("jwt_token")
    if jwt_token:
        try:
            from auth_service.services.jwt import get_jwt_service
            jwt_service = get_jwt_service()
            payload = jwt_service.verify_token(jwt_token)

            # Create UserSession from JWT payload
            return UserSession(
                user_id=payload.get("sub", payload.get("user_id", "")),
                email=payload.get("email", ""),
                name=payload.get("name", payload.get("sub", "")),
                role=payload.get("role", "user"),
                group_id=payload.get("group_id"),
                group_name=payload.get("group_name"),
                jwt=jwt_token,
            )
        except Exception as e:
            logger.warning(f"JWT verification failed: {e}")

    # No valid authentication found
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
    )


async def require_admin(user: UserSession = Depends(get_current_user)) -> UserSession:
    """
    Dependency: Require admin role (proxy_admin)

    Raises:
        HTTPException: 403 if user is not admin
    """
    if user.role != "proxy_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return user


def get_origin(request: Request) -> Optional[str]:
    """Extract Origin header from request"""
    return request.headers.get("origin")


async def verify_csrf(
    request: Request,
    origin: Optional[str] = Depends(get_origin),
):
    """
    Verify CSRF protection for state-changing requests

    Exemptions:
    - GET requests (read-only)
    - Specific paths (SSO callbacks, public endpoints)

    Raises:
        HTTPException: 403 if CSRF check fails
    """
    # Allow GET requests
    if request.method == "GET":
        return

    # Exempt paths
    exempt_paths = [
        "/",  # Landing page
        "/auth/callback",  # SSO callback
        "/auth/sso-redirect",  # SSO redirect
        "/health",  # Health check
    ]

    if request.url.path in exempt_paths:
        return

    # Verify Origin header matches AUTH_SERVICE_URL
    from auth_service.config import settings

    if not origin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing Origin header",
        )

    expected_origin = settings.auth_service_url.rstrip("/")
    if origin.rstrip("/") != expected_origin:
        logger.warning(f"CSRF check failed: origin={origin}, expected={expected_origin}")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid origin",
        )
