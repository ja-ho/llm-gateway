"""Redis client wrapper with connection pooling"""

import logging
from typing import Optional
import redis.asyncio as aioredis

from auth_service.config import settings

logger = logging.getLogger(__name__)


class RedisClient:
    """Redis client singleton with connection pooling"""

    _instance: Optional[aioredis.Redis] = None

    @classmethod
    async def get_instance(cls) -> aioredis.Redis:
        """Get or create Redis connection instance"""
        if cls._instance is None:
            cls._instance = await aioredis.from_url(
                settings.redis_url,
                decode_responses=True,
                retry_on_error=[ConnectionError, TimeoutError],
                health_check_interval=10,
                max_connections=50,
            )
            logger.info(f"Redis connection established: {settings.redis_url}")

        return cls._instance

    @classmethod
    async def close(cls):
        """Close Redis connection"""
        if cls._instance:
            await cls._instance.close()
            cls._instance = None
            logger.info("Redis connection closed")


# Singleton getter
async def get_redis() -> Optional[aioredis.Redis]:
    """
    Get Redis instance (FastAPI dependency)

    Returns:
        Redis instance or None if connection fails

    Note: Redis is optional. If connection fails, auth service will
    run in stateless mode (JWT cookies instead of Redis sessions).
    """
    try:
        return await RedisClient.get_instance()
    except Exception as e:
        logger.warning(f"Redis connection failed: {e}. Running in stateless mode.")
        return None
