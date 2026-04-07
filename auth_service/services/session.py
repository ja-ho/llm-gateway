"""Session management service"""

import secrets
import logging
from typing import Optional
import redis.asyncio as aioredis

from auth_service.models import UserSession
from auth_service.config import settings

logger = logging.getLogger(__name__)


class SessionService:
    """Handle user session creation, retrieval, and deletion"""

    def __init__(self, redis: aioredis.Redis):
        self.redis = redis
        self.session_ttl = settings.session_ttl

    async def create_session(self, user_data: dict) -> str:
        """
        Create a new user session in Redis

        Args:
            user_data: User information (user_id, email, name, role)

        Returns:
            session_id: Unique session identifier
        """
        session_id = secrets.token_urlsafe(32)

        session = UserSession(
            user_id=user_data["user_id"],
            email=user_data.get("email", ""),
            name=user_data.get("name", user_data["user_id"]),
            role=user_data.get("role", settings.default_user_role),
        )

        await self.redis.setex(
            f"session:{session_id}",
            self.session_ttl,
            session.model_dump_json(),
        )

        logger.info(f"Session created: user={user_data['user_id']}, session_id={session_id[:16]}...")
        return session_id

    async def get_session(self, session_id: str) -> Optional[UserSession]:
        """
        Retrieve session from Redis

        Args:
            session_id: Session identifier

        Returns:
            UserSession or None if not found/expired
        """
        if not session_id:
            return None

        session_data = await self.redis.get(f"session:{session_id}")

        if not session_data:
            logger.debug(f"Session not found or expired: {session_id[:16]}...")
            return None

        return UserSession.model_validate_json(session_data)

    async def delete_session(self, session_id: str):
        """
        Delete session from Redis

        Args:
            session_id: Session identifier
        """
        await self.redis.delete(f"session:{session_id}")
        logger.info(f"Session deleted: {session_id[:16]}...")

    async def refresh_session(self, session_id: str) -> bool:
        """
        Refresh session TTL

        Args:
            session_id: Session identifier

        Returns:
            True if refreshed, False if session doesn't exist
        """
        result = await self.redis.expire(f"session:{session_id}", self.session_ttl)
        return bool(result)
