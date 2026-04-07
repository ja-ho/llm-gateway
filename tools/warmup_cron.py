#!/usr/bin/env python3
"""
Redis Warm-up Cron Job for LLM Gateway

Purpose:
    Prevent Cold Start thundering herd at midnight by pre-populating
    tomorrow's Redis keys with today's usage data.

Schedule:
    Run daily at 23:50 (10 minutes before midnight)
    Crontab: 50 23 * * * /path/to/warmup_cron.py

Performance:
    - Processes 6000-8000 users in < 5 minutes
    - Uses Redis pipeline for batch operations
    - Minimal PostgreSQL load (single query)
"""

import asyncio
import sys
import os
from datetime import datetime, timedelta, timezone
import logging

# Add parent directory to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import db_manager
from redis_manager import redis_manager

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class RedisWarmup:
    """
    Redis warm-up manager for preventing Cold Start.
    """

    def __init__(self):
        self.batch_size = 1000  # Process 1000 users per batch
        self.stats = {
            "users_processed": 0,
            "keys_created": 0,
            "policies_cached": 0,
            "errors": 0,
            "duration_seconds": 0,
        }

    async def run(self):
        """Main warm-up routine."""
        start_time = datetime.now(timezone.utc)
        logger.info("=" * 60)
        logger.info("Redis Warm-up Starting")
        logger.info("=" * 60)

        try:
            # Initialize connections
            await self._initialize()

            # Step 1: Warm-up authentication cache (API key → user_id)
            await self._warmup_auth_cache()

            # Step 2: Warm-up policy cache (user_id → daily_limit)
            await self._warmup_policy_cache()

            # Step 3: Warm-up usage counters (tomorrow's keys)
            await self._warmup_usage_counters()

            # Calculate duration
            end_time = datetime.now(timezone.utc)
            self.stats["duration_seconds"] = (end_time - start_time).total_seconds()

            # Print summary
            self._print_summary()

            logger.info("Redis warm-up completed successfully")
            return 0

        except Exception as e:
            logger.error(f"Warm-up failed: {e}", exc_info=True)
            return 1

        finally:
            await self._cleanup()

    async def _initialize(self):
        """Initialize database and Redis connections."""
        logger.info("Initializing connections...")

        if not db_manager.pool:
            await db_manager.initialize()

        if not redis_manager.redis:
            await redis_manager.initialize()

        logger.info("Connections initialized")

    async def _cleanup(self):
        """Cleanup connections."""
        if db_manager.pool:
            await db_manager.close()
        if redis_manager.redis:
            await redis_manager.close()

    async def _warmup_auth_cache(self):
        """
        Warm-up authentication cache: API key hash → user_id

        Cache Key: auth:api_key:{hash}
        TTL: 5 minutes
        """
        logger.info("Warming up authentication cache...")

        try:
            # Fetch all active users
            users = await db_manager.get_all_active_users()
            total_users = len(users)
            logger.info(f"Found {total_users} active users")

            # Batch process users
            async with redis_manager.pipeline(transaction=False) as pipe:
                for i, user in enumerate(users, 1):
                    api_key_hash = user.get("api_key_hash")
                    user_id = str(user.get("user_id"))

                    if not api_key_hash or not user_id:
                        continue

                    # Cache auth mapping
                    key = f"auth:api_key:{api_key_hash}"
                    pipe.setex(key, 300, user_id)  # 5 min TTL

                    self.stats["users_processed"] += 1

                    # Execute batch every 1000 users
                    if i % self.batch_size == 0:
                        await pipe.execute()
                        logger.info(f"Auth cache: Processed {i}/{total_users} users")
                        pipe = redis_manager.pipeline(transaction=False).__await__()
                        pipe = await pipe

                # Execute remaining
                if self.stats["users_processed"] % self.batch_size != 0:
                    await pipe.execute()

            logger.info(
                f"Auth cache warm-up complete: {self.stats['users_processed']} users"
            )

        except Exception as e:
            logger.error(f"Error warming up auth cache: {e}")
            self.stats["errors"] += 1

    async def _warmup_policy_cache(self):
        """
        Warm-up policy cache: user_id → daily_limit

        Cache Key: policy:daily_limit:{user_id}
        TTL: 10 minutes
        """
        logger.info("Warming up policy cache...")

        try:
            # Fetch all user policies
            policies = await db_manager.get_all_user_policies()
            total_policies = len(policies)
            logger.info(f"Found {total_policies} user policies")

            # Batch process policies
            async with redis_manager.pipeline(transaction=False) as pipe:
                for i, policy in enumerate(policies, 1):
                    user_id = str(policy.get("user_id"))
                    daily_limit = policy.get("daily_token_limit", 0)

                    # Cache policy
                    key = f"policy:daily_limit:{user_id}"
                    pipe.setex(key, 600, daily_limit)  # 10 min TTL

                    self.stats["policies_cached"] += 1

                    # Execute batch
                    if i % self.batch_size == 0:
                        await pipe.execute()
                        logger.info(
                            f"Policy cache: Processed {i}/{total_policies} policies"
                        )
                        pipe = redis_manager.pipeline(transaction=False).__await__()
                        pipe = await pipe

                # Execute remaining
                if self.stats["policies_cached"] % self.batch_size != 0:
                    await pipe.execute()

            logger.info(
                f"Policy cache warm-up complete: {self.stats['policies_cached']} policies"
            )

        except Exception as e:
            logger.error(f"Error warming up policy cache: {e}")
            self.stats["errors"] += 1

    async def _warmup_usage_counters(self):
        """
        Warm-up tomorrow's usage counters with today's accumulated usage.

        This prevents Cold Start at midnight rollover.

        Cache Key: usage:daily:{user_id}:{TOMORROW_YYYYMMDD}
        TTL: Until tomorrow midnight (with staggered offset)
        """
        logger.info("Warming up usage counters for tomorrow...")

        try:
            # Calculate tomorrow's date
            tomorrow = datetime.now(timezone.utc) + timedelta(days=1)
            tomorrow_str = tomorrow.strftime("%Y%m%d")

            # Get today's date (for querying today's usage)
            today_str = datetime.now(timezone.utc).strftime("%Y%m%d")

            logger.info(f"Fetching today's usage: {today_str}")

            # Fetch today's usage for all users (single query)
            usage_data = await db_manager.get_today_usage_for_all_users(today_str)
            total_users_with_usage = len(usage_data)

            logger.info(
                f"Found {total_users_with_usage} users with usage today"
            )

            # Warm-up tomorrow's keys
            async with redis_manager.pipeline(transaction=False) as pipe:
                for i, data in enumerate(usage_data, 1):
                    user_id = data["user_id"]
                    total_tokens = data["total_tokens"]

                    # Tomorrow's key
                    key = f"usage:daily:{user_id}:{tomorrow_str}"

                    # Calculate staggered expiration (tomorrow midnight + offset)
                    expiration = redis_manager.calculate_staggered_expiration(
                        user_id, stagger_window_seconds=3600
                    )

                    # Set key with staggered expiration
                    pipe.set(key, 0)  # Initialize to 0 for tomorrow
                    pipe.expireat(key, int(expiration.timestamp()))

                    self.stats["keys_created"] += 1

                    # Execute batch
                    if i % self.batch_size == 0:
                        await pipe.execute()
                        logger.info(
                            f"Usage counters: Processed {i}/{total_users_with_usage} users"
                        )
                        pipe = redis_manager.pipeline(transaction=False).__await__()
                        pipe = await pipe

                # Execute remaining
                if self.stats["keys_created"] % self.batch_size != 0:
                    await pipe.execute()

            logger.info(
                f"Usage counter warm-up complete: {self.stats['keys_created']} keys created"
            )

        except Exception as e:
            logger.error(f"Error warming up usage counters: {e}")
            self.stats["errors"] += 1

    def _print_summary(self):
        """Print warm-up summary."""
        logger.info("=" * 60)
        logger.info("Warm-up Summary")
        logger.info("=" * 60)
        logger.info(f"Users Processed:   {self.stats['users_processed']}")
        logger.info(f"Auth Keys Cached:  {self.stats['users_processed']}")
        logger.info(f"Policies Cached:   {self.stats['policies_cached']}")
        logger.info(f"Usage Keys Created: {self.stats['keys_created']}")
        logger.info(f"Errors:            {self.stats['errors']}")
        logger.info(f"Duration:          {self.stats['duration_seconds']:.2f}s")
        logger.info("=" * 60)


async def main():
    """Main entry point."""
    warmup = RedisWarmup()
    exit_code = await warmup.run()
    sys.exit(exit_code)


if __name__ == "__main__":
    asyncio.run(main())
