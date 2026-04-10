"""FastAPI dependencies for request handling"""

import logging
from typing import Optional
from fastapi import Request, HTTPException, status, Depends
import redis.asyncio as aioredis

from auth_service.models import UserSession
from auth_service.services import SessionService, LiteLLMClient
from auth_service.services.database_client import db_client, DatabaseClient
from auth_service.utils import get_redis

logger = logging.getLogger(__name__)


def get_session_cookie(request: Request) -> Optional[str]:
    """Extract session ID from cookie"""
    return request.cookies.get("session_id")


async def get_session_service(redis: aioredis.Redis = Depends(get_redis)) -> SessionService:
    """Get SessionService instance"""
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

    Raises:
        HTTPException: 401 if not authenticated or session invalid
    """
    session_id = get_session_cookie(request)
    if not session_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    session = await session_service.get_session(session_id)
    if not session:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        )

    return session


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
