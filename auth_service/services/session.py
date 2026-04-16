"""Session management service"""

import secrets
import logging
from typing import Optional

try:
    import redis.asyncio as aioredis
    REDIS_AVAILABLE = True
except ImportError:
    REDIS_AVAILABLE = False
    aioredis = None

from auth_service.models import UserSession
from auth_service.config import settings

logger = logging.getLogger(__name__)


class SessionService:
    """
    Handle user session creation, retrieval, and deletion

    Note: Redis is optional. If Redis is not available, sessions will be
    stored in JWT cookies (stateless mode).
    """

    def __init__(self, redis: Optional[aioredis.Redis] = None):
        self.redis = redis
        self.session_ttl = settings.session_ttl
        self.stateless_mode = redis is None

        if self.stateless_mode:
            logger.warning("Running in stateless mode (no Redis). Sessions will use JWT cookies.")

    async def create_session(self, user_data: dict) -> str:
        """
        Create a new user session

        In Redis mode: Stores session in Redis
        In stateless mode: Returns special token indicating JWT should be used

        Args:
            user_data: User information (user_id, email, name, role)

        Returns:
            session_id: Unique session identifier (or "stateless" in stateless mode)
        """
        if self.stateless_mode:
            # Stateless mode: Don't store session, return special marker
            logger.info(f"Stateless mode: user={user_data['user_id']} authenticated via JWT")
            return "stateless"

        session_id = secrets.token_urlsafe(32)

        session = UserSession(
            user_id=user_data["user_id"],
            email=user_data.get("email", ""),
            name=user_data.get("name", user_data["user_id"]),
            role=user_data.get("role", settings.default_user_role),
            jwt=user_data.get("jwt"),  # Store JWT in session
            team_id=user_data.get("team_id"),
            team_name=user_data.get("team_name"),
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
            UserSession or None if not found/expired/stateless
        """
        if not session_id or session_id == "stateless" or self.stateless_mode:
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
        if self.stateless_mode or session_id == "stateless":
            logger.debug("Stateless mode: No session to delete")
            return

        await self.redis.delete(f"session:{session_id}")
        logger.info(f"Session deleted: {session_id[:16]}...")

    async def refresh_session(self, session_id: str) -> bool:
        """
        Refresh session TTL

        Args:
            session_id: Session identifier

        Returns:
            True if refreshed, False if session doesn't exist/stateless
        """
        if self.stateless_mode or session_id == "stateless":
            return False

        result = await self.redis.expire(f"session:{session_id}", self.session_ttl)
        return bool(result)
