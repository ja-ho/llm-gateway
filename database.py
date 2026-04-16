"""
Enterprise Database Manager for LLM Gateway
Optimized for Cold Start scenarios only - minimizes DB access.

Key Principle:
- PostgreSQL is used ONLY for Cold Start (Redis key missing)
- All hot path operations go through Redis
- Fast timeouts (100ms) to prevent blocking
"""

import asyncpg
import os
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone, timedelta
import logging

logger = logging.getLogger(__name__)


class EnterpriseDatabaseManager:
    """
    Database manager optimized for enterprise gateway.

    Design Philosophy:
    - Cold Start only: PostgreSQL accessed only when Redis keys missing
    - Fast timeouts: 100ms command timeout (fail fast)
    - Read-heavy optimization: Connection pool sized for burst reads
    - No writes in hot path: All logging goes through Vector → Kafka pipeline
    """

    def __init__(self):
        self.pool: Optional[asyncpg.Pool] = None

    async def initialize(self):
        """Initialize connection pool optimized for Cold Start reads."""
        try:
            self.pool = await asyncpg.create_pool(
                host=os.getenv("POSTGRES_HOST", "localhost"),
                port=int(os.getenv("POSTGRES_PORT", "5432")),
                database=os.getenv("POSTGRES_DB", "llm_gateway"),
                user=os.getenv("POSTGRES_USER", "postgres"),
                password=os.getenv("POSTGRES_PASSWORD", ""),
                # Optimized for 10K users Cold Start burst reads
                min_size=20,  # Always warm connections ready (increased for 10K users)
                max_size=150,  # Handle Cold Start bursts (e.g., midnight rollover, 100+ concurrent)
                max_queries=50000,
                max_inactive_connection_lifetime=300,
                command_timeout=0.15,  # 150ms timeout (stability for high load)
            )
            logger.info("Enterprise PostgreSQL pool initialized (Cold Start optimized)")
        except Exception as e:
            logger.error(f"Failed to initialize PostgreSQL pool: {e}")
            raise

    async def close(self):
        """Close connection pool gracefully."""
        if self.pool:
            await self.pool.close()
            logger.info("PostgreSQL connection pool closed")

    # ========================================================================
    # Cold Start Methods (Redis Key Initialization)
    # ========================================================================

    async def get_daily_usage_from_db(self, user_id: str, date_str: str) -> int:
        """
        Query today's accumulated token usage from database.

        This is ONLY called during Cold Start (Redis key missing).

        Args:
            user_id: User identifier
            date_str: Date string in YYYYMMDD format

        Returns:
            Total tokens used today (from logs table)

        Performance:
            - Timeout: 100ms
            - Fail-safe: Returns 0 on error/timeout
        """
        try:
            # Parse date string to datetime range (FIXED: inclusive of entire day)
            date_obj = datetime.strptime(date_str, "%Y%m%d").replace(tzinfo=timezone.utc)
            start_of_day = date_obj
            # Use next day midnight for proper time range (23:59:59.999 included)
            next_day = start_of_day + timedelta(days=1)

            async with self.pool.acquire() as conn:
                result = await conn.fetchval(
                    """
                    SELECT COALESCE(SUM(total_tokens), 0)
                    FROM token_usage_logs
                    WHERE user_id = $1
                      AND created_at >= $2
                      AND created_at < $3
                    """,
                    user_id,
                    start_of_day,
                    next_day,  # Fixed: now includes 23:59:59.001-999
                    timeout=0.15  # 150ms timeout (stability for 10K users)
                )

                logger.info(
                    f"Cold Start: Fetched daily usage for user={user_id}, "
                    f"date={date_str}, usage={result}"
                )

                return int(result) if result else 0

        except asyncpg.exceptions.QueryCanceledError:
            logger.error(
                f"Query timeout (100ms) for user={user_id}, date={date_str}"
            )
            # Fail-open: Return 0 to allow request
            return 0
        except Exception as e:
            logger.error(
                f"Error fetching daily usage for user={user_id}: {e}",
                exc_info=True
            )
            return 0

    async def get_user_policy(self, user_id: str) -> Optional[Dict[str, Any]]:
        """
        Get user's rate limiting policy from database.

        Policy Resolution Priority:
        1. Agent's policy (if user belongs to an agent)
        2. Group's policy (if user belongs to a group)
        3. User's individual policy (if assigned)
        4. Default policy (unlimited)

        This is called during Cold Start to populate Redis cache.

        Returns:
            Policy dict with daily_token_limit, over_limit_action, fallback_model, agent_id, group_id, role
        """
        try:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow(
                    """
                    SELECT
                        COALESCE(agent_p.daily_token_limit, group_p.daily_token_limit, user_p.daily_token_limit, 0) as daily_token_limit,
                        COALESCE(agent_p.monthly_token_limit, group_p.monthly_token_limit, user_p.monthly_token_limit, 0) as monthly_token_limit,
                        COALESCE(agent_p.over_limit_action, group_p.over_limit_action, user_p.over_limit_action, 'BLOCK') as over_limit_action,
                        COALESCE(agent_p.fallback_model, group_p.fallback_model, user_p.fallback_model) as fallback_model,
                        COALESCE(agent_p.rpm_limit, group_p.rpm_limit, user_p.rpm_limit, 12) as rpm_limit,
                        -- Model transformation fields (Migration 004)
                        COALESCE(agent_p.model_token_limits, group_p.model_token_limits, user_p.model_token_limits, '{}'::jsonb) as model_token_limits,
                        COALESCE(agent_p.transformation_chain, group_p.transformation_chain, user_p.transformation_chain, '[]'::jsonb) as transformation_chain,
                        COALESCE(agent_p.model_limit_period, group_p.model_limit_period, user_p.model_limit_period, 'daily') as model_limit_period,
                        COALESCE(agent_p.enable_model_transformation, group_p.enable_model_transformation, user_p.enable_model_transformation, FALSE) as enable_model_transformation,
                        -- Cost tracking fields (Migration 005)
                        COALESCE(agent_p.daily_cost_limit, group_p.daily_cost_limit, user_p.daily_cost_limit) as daily_cost_limit,
                        COALESCE(agent_p.monthly_cost_limit, group_p.monthly_cost_limit, user_p.monthly_cost_limit) as monthly_cost_limit,
                        COALESCE(agent_p.use_daily_cost_limit, group_p.use_daily_cost_limit, user_p.use_daily_cost_limit, FALSE) as use_daily_cost_limit,
                        COALESCE(agent_p.use_monthly_cost_limit, group_p.use_monthly_cost_limit, user_p.use_monthly_cost_limit, FALSE) as use_monthly_cost_limit,
                        COALESCE(agent_p.cost_over_limit_action, group_p.cost_over_limit_action, user_p.cost_over_limit_action, 'INHERIT_TOKEN') as cost_over_limit_action,
                        -- PEAK policy fields (Migration 005)
                        COALESCE(agent_p.enable_peak_detection, group_p.enable_peak_detection, user_p.enable_peak_detection, FALSE) as enable_peak_detection,
                        COALESCE(agent_p.peak_time_start, group_p.peak_time_start, user_p.peak_time_start, '00:00') as peak_time_start,
                        COALESCE(agent_p.peak_time_end, group_p.peak_time_end, user_p.peak_time_end, '00:00') as peak_time_end,
                        COALESCE(agent_p.ttft_percentile, group_p.ttft_percentile, user_p.ttft_percentile, 75) as ttft_percentile,
                        COALESCE(agent_p.ttft_enter_sec, group_p.ttft_enter_sec, user_p.ttft_enter_sec, 5.0) as ttft_enter_sec,
                        COALESCE(agent_p.ttft_exit_sec, group_p.ttft_exit_sec, user_p.ttft_exit_sec, 2.0) as ttft_exit_sec,
                        COALESCE(agent_p.daily_token_cap, group_p.daily_token_cap, user_p.daily_token_cap) as daily_token_cap,
                        COALESCE(agent_p.peak_rpm_limit, group_p.peak_rpm_limit, user_p.peak_rpm_limit, 25) as peak_rpm_limit,
                        COALESCE(agent_p.min_ttft_samples, group_p.min_ttft_samples, user_p.min_ttft_samples, 10) as min_ttft_samples,
                        -- User/Agent/Group context
                        u.agent_id,
                        a.agent_name,
                        a.agent_type,
                        u.group_id,
                        g.group_name,
                        g.allowed_models,
                        g.allowed_routes,
                        u.role
                    FROM users u
                    LEFT JOIN agents a ON u.agent_id = a.id
                    LEFT JOIN groups g ON u.group_id = g.id
                    LEFT JOIN usage_policies agent_p ON a.policy_id = agent_p.id
                    LEFT JOIN usage_policies group_p ON g.policy_id = group_p.id
                    LEFT JOIN usage_policies user_p ON u.policy_id = user_p.id
                    WHERE u.id = $1
                    """,
                    user_id,
                    # timeout inherited from pool command_timeout
                )

                if row:
                    return dict(row)

                # No policy found, return defaults
                return {
                    "daily_token_limit": 0,  # Unlimited
                    "monthly_token_limit": 0,
                    "over_limit_action": "BLOCK",
                    "fallback_model": None,
                    "rpm_limit": 12,
                    # Model transformation defaults
                    "model_token_limits": {},
                    "transformation_chain": [],
                    "model_limit_period": "daily",
                    "enable_model_transformation": False,
                    # Cost tracking defaults (Migration 005)
                    "daily_cost_limit": None,
                    "monthly_cost_limit": None,
                    "use_daily_cost_limit": False,
                    "use_monthly_cost_limit": False,
                    "cost_over_limit_action": "INHERIT_TOKEN",
                    # PEAK policy defaults (Migration 005)
                    "enable_peak_detection": False,
                    "peak_time_start": "00:00",
                    "peak_time_end": "00:00",
                    "ttft_percentile": 75,
                    "ttft_enter_sec": 5.0,
                    "ttft_exit_sec": 2.0,
                    "daily_token_cap": None,
                    "peak_rpm_limit": 25,
                    "min_ttft_samples": 10,
                    # Context
                    "agent_id": None,
                    "agent_name": None,
                    "agent_type": None,
                    "group_id": None,
                    "group_name": None,
                    "allowed_models": [],
                    "allowed_routes": [],
                    "role": "user",
                }

        except asyncpg.exceptions.QueryCanceledError:
            logger.error(f"Query timeout getting policy for user={user_id}")
            return {"daily_token_limit": 0}  # Fail-open
        except Exception as e:
            logger.error(f"Error fetching policy for user={user_id}: {e}")
            return {"daily_token_limit": 0}

    async def get_user_by_api_key(self, api_key_hash: str) -> Optional[Dict[str, Any]]:
        """
        Authenticate API key and get user info (including agent).

        This is called during Cold Start for new API keys.

        Returns:
            {
                "user_id": int,  # BIGINT
                "group_id": int,  # BIGINT (nullable)
                "agent_id": int,  # BIGINT (nullable)
                "user_policy_id": int,
                "is_active": bool
            }
        """
        try:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow(
                    """
                    SELECT
                        u.id as user_id,
                        u.group_id,
                        u.agent_id,
                        u.policy_id as user_policy_id,
                        u.is_active
                    FROM users u
                    WHERE u.api_key_hash = $1
                      AND u.is_active = TRUE
                    """,
                    api_key_hash,
                    # timeout inherited from pool command_timeout
                )

                return dict(row) if row else None

        except asyncpg.exceptions.QueryCanceledError:
            logger.error(f"Query timeout for API key authentication")
            return None
        except Exception as e:
            logger.error(f"Error authenticating API key: {e}")
            return None

    # ========================================================================
    # Budget Methods (Migration 006)
    # ========================================================================

    async def get_global_budget_thresholds(self) -> Dict[str, int]:
        """
        Get global budget warning thresholds from global_config table.

        Returns:
            {
                "threshold_1": int,  # Default: 80
                "threshold_2": int   # Default: 90
            }

        These thresholds determine when budget warning headers are added:
        - threshold_1 (80%): Warning status
        - threshold_2 (90%): Critical status
        """
        try:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow(
                    """
                    SELECT
                        COALESCE(budget_warning_threshold_1, 80) as threshold_1,
                        COALESCE(budget_warning_threshold_2, 90) as threshold_2
                    FROM global_config
                    LIMIT 1
                    """
                )

                if row:
                    return {
                        "threshold_1": row["threshold_1"],
                        "threshold_2": row["threshold_2"]
                    }

                # No global_config row exists, return defaults
                logger.warning("No global_config found, using default budget thresholds (80, 90)")
                return {
                    "threshold_1": 80,
                    "threshold_2": 90
                }

        except Exception as e:
            logger.error(f"Error fetching global budget thresholds: {e}")
            # Fail-open with defaults
            return {
                "threshold_1": 80,
                "threshold_2": 90
            }

    async def get_user_cost_summary(self, user_id: str) -> Dict[str, Any]:
        """
        Get comprehensive cost summary for a user (for API endpoint).

        Combines:
        - Current costs from Redis (via redis_manager)
        - Cost limits from policy (via get_user_policy)

        Returns:
            {
                "user_id": str,
                "daily_cost": float,
                "daily_limit": float,
                "daily_percentage": float,
                "monthly_cost": float,
                "monthly_limit": float,
                "monthly_percentage": float
            }

        Used by: GET /api/v1/usage/cost endpoint
        """
        try:
            from redis_manager import redis_manager

            # Get current costs from Redis
            daily_cost = await redis_manager.get_daily_cost(user_id)
            monthly_cost = await redis_manager.get_monthly_cost(user_id)

            # Get policy (includes cost limits)
            policy = await self.get_user_policy(user_id)

            daily_limit = policy.get("daily_cost_limit") or 0.0
            monthly_limit = policy.get("monthly_cost_limit") or 0.0

            # Calculate percentages
            daily_percentage = (daily_cost / daily_limit * 100.0) if daily_limit > 0 else 0.0
            monthly_percentage = (monthly_cost / monthly_limit * 100.0) if monthly_limit > 0 else 0.0

            return {
                "user_id": user_id,
                "daily_cost": round(daily_cost, 2),
                "daily_limit": round(daily_limit, 2),
                "daily_percentage": round(daily_percentage, 2),
                "monthly_cost": round(monthly_cost, 2),
                "monthly_limit": round(monthly_limit, 2),
                "monthly_percentage": round(monthly_percentage, 2)
            }

        except Exception as e:
            logger.error(f"Error getting cost summary for user={user_id}: {e}")
            # Return zero values on error
            return {
                "user_id": user_id,
                "daily_cost": 0.0,
                "daily_limit": 0.0,
                "daily_percentage": 0.0,
                "monthly_cost": 0.0,
                "monthly_limit": 0.0,
                "monthly_percentage": 0.0
            }

    # ========================================================================
    # Warm-up Methods (Pre-populate Redis)
    # ========================================================================

    async def get_all_active_users(self) -> List[Dict[str, Any]]:
        """
        Fetch all active users for cache warming.

        This is called by warm-up cron job (NOT in request path).
        """
        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch(
                    """
                    SELECT
                        u.id as user_id,
                        u.api_key_hash,
                        u.group_id,
                        u.policy_id
                    FROM users u
                    WHERE u.is_active = TRUE
                    """
                )
                return [dict(row) for row in rows]
        except Exception as e:
            logger.error(f"Error fetching active users: {e}")
            return []

    async def get_all_user_policies(self) -> List[Dict[str, Any]]:
        """
        Fetch all user policies for cache warming.

        This is called by warm-up cron job (NOT in request path).
        """
        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch(
                    """
                    SELECT
                        u.id as user_id,
                        p.daily_token_limit,
                        p.monthly_token_limit
                    FROM users u
                    LEFT JOIN usage_policies p ON u.policy_id = p.id
                    WHERE u.is_active = TRUE
                    """
                )
                return [dict(row) for row in rows]
        except Exception as e:
            logger.error(f"Error fetching user policies: {e}")
            return []

    async def get_today_usage_for_all_users(self, date_str: str) -> List[Dict[str, Any]]:
        """
        Fetch today's usage for all active users (for warm-up).

        This is called by warm-up cron job before midnight rollover.

        Args:
            date_str: Date string in YYYYMMDD format

        Returns:
            List of {user_id, total_tokens}
        """
        try:
            date_obj = datetime.strptime(date_str, "%Y%m%d").replace(tzinfo=timezone.utc)
            start_of_day = date_obj
            # Use next day midnight for proper time range (FIXED: 23:59:59.999 included)
            next_day = start_of_day + timedelta(days=1)

            async with self.pool.acquire() as conn:
                rows = await conn.fetch(
                    """
                    SELECT
                        user_id,
                        SUM(total_tokens) as total_tokens
                    FROM token_usage_logs
                    WHERE created_at >= $1
                      AND created_at < $2
                    GROUP BY user_id
                    """,
                    start_of_day,
                    next_day,  # Fixed: now includes last second of day
                    timeout=10.0  # Longer timeout for batch operation
                )

                return [{"user_id": str(row["user_id"]), "total_tokens": int(row["total_tokens"])} for row in rows]

        except Exception as e:
            logger.error(f"Error fetching today's usage for all users: {e}")
            return []

    # ========================================================================
    # Agent Management (for UC 1.2 and UC 1.5)
    # ========================================================================

    async def get_agent_by_id(self, agent_id: str) -> Optional[Dict[str, Any]]:
        """
        Get agent information by ID.

        Returns:
            {
                "agent_id": UUID,
                "agent_name": str,
                "agent_type": "internal_model_agent" | "external_model_agent",
                "policy_id": int,
                "is_active": bool
            }
        """
        try:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow(
                    """
                    SELECT
                        id as agent_id,
                        agent_name,
                        agent_type,
                        description,
                        policy_id,
                        is_active
                    FROM agents
                    WHERE id = $1
                    """,
                    agent_id,
                    timeout=0.1
                )
                return dict(row) if row else None

        except Exception as e:
            logger.error(f"Error fetching agent {agent_id}: {e}")
            return None

    async def get_all_agents(self) -> List[Dict[str, Any]]:
        """
        Fetch all agents for admin panel.

        Returns:
            List of agent dicts with policy info
        """
        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch(
                    """
                    SELECT
                        a.id as agent_id,
                        a.agent_name,
                        a.agent_type,
                        a.description,
                        a.is_active,
                        p.policy_name,
                        p.daily_token_limit,
                        p.over_limit_action,
                        p.fallback_model
                    FROM agents a
                    LEFT JOIN usage_policies p ON a.policy_id = p.id
                    ORDER BY a.agent_type, a.agent_name
                    """
                )
                return [dict(row) for row in rows]

        except Exception as e:
            logger.error(f"Error fetching all agents: {e}")
            return []

    async def create_agent(
        self,
        agent_name: str,
        agent_type: str,
        description: str,
        policy_id: int
    ) -> Optional[str]:
        """
        Create a new agent.

        Args:
            agent_name: Unique name (e.g., 'slack-bot')
            agent_type: 'internal_model_agent' or 'external_model_agent'
            description: Human-readable description
            policy_id: ID of usage policy

        Returns:
            agent_id (int BIGINT) if created successfully, None on error
        """
        try:
            async with self.pool.acquire() as conn:
                agent_id = await conn.fetchval(
                    """
                    INSERT INTO agents (agent_name, agent_type, description, policy_id)
                    VALUES ($1, $2, $3, $4)
                    RETURNING id
                    """,
                    agent_name,
                    agent_type,
                    description,
                    policy_id,
                    timeout=1.0
                )
                logger.info(f"Created agent: {agent_name} (type={agent_type}, id={agent_id})")
                return agent_id  # Return int

        except Exception as e:
            logger.error(f"Error creating agent {agent_name}: {e}")
            return None

    async def update_agent_policy(self, agent_id: int, policy_id: int) -> bool:
        """
        Update agent's policy (for UC 1.2/1.5 admin operations).

        Args:
            agent_id: Agent UUID
            policy_id: New policy ID

        Returns:
            True if updated successfully
        """
        try:
            async with self.pool.acquire() as conn:
                result = await conn.execute(
                    """
                    UPDATE agents
                    SET policy_id = $1,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $2
                    """,
                    policy_id,
                    agent_id,
                    timeout=1.0
                )

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.info(f"Updated policy for agent {agent_id}: policy_id={policy_id}")
                    return True
                else:
                    logger.warning(f"Agent {agent_id} not found")
                    return False

        except Exception as e:
            logger.error(f"Error updating agent policy for {agent_id}: {e}")
            return False

    async def block_agent(self, agent_id: str) -> bool:
        """
        Block agent (set is_active = FALSE).

        All users belonging to this agent will be blocked.

        Args:
            agent_id: Agent UUID

        Returns:
            True if blocked successfully
        """
        try:
            async with self.pool.acquire() as conn:
                result = await conn.execute(
                    """
                    UPDATE agents
                    SET is_active = FALSE,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1
                      AND is_active = TRUE
                    """,
                    agent_id,
                    timeout=1.0
                )

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.warning(f"Agent blocked: {agent_id}")
                    return True
                else:
                    logger.info(f"Agent {agent_id} already inactive or not found")
                    return False

        except Exception as e:
            logger.error(f"Error blocking agent {agent_id}: {e}")
            return False

    # ========================================================================
    # Group Management (Group-based Token and Permission Control - Hierarchical)
    # ========================================================================

    async def get_group_by_id(self, group_id: str) -> Optional[Dict[str, Any]]:
        """
        Get group information by ID.

        Returns:
            {
                "group_id": UUID,
                "group_name": str,
                "parent_group_id": UUID,
                "depth_level": int,
                "description": str,
                "policy_id": int,
                "allowed_models": list,
                "allowed_routes": list,
                "is_active": bool
            }
        """
        try:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow(
                    """
                    SELECT
                        id as group_id,
                        group_name,
                        parent_group_id,
                        depth_level,
                        description,
                        policy_id,
                        allowed_models,
                        allowed_routes,
                        is_active
                    FROM groups
                    WHERE id = $1
                    """,
                    group_id,
                    # timeout inherited from pool command_timeout
                )
                return dict(row) if row else None

        except Exception as e:
            logger.error(f"Error fetching group {group_id}: {e}")
            return None

    async def get_all_groups(self) -> List[Dict[str, Any]]:
        """
        Fetch all groups for admin panel.

        Returns:
            List of group dicts with policy and member count
        """
        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch(
                    """
                    SELECT
                        g.id as group_id,
                        g.group_name,
                        g.description,
                        g.is_active,
                        g.allowed_models,
                        g.allowed_routes,
                        p.policy_name,
                        p.daily_token_limit,
                        p.monthly_token_limit,
                        p.over_limit_action,
                        p.fallback_model,
                        COUNT(DISTINCT u.id) as member_count
                    FROM groups g
                    LEFT JOIN usage_policies p ON g.policy_id = p.id
                    LEFT JOIN users u ON u.group_id = g.id
                    GROUP BY g.id, g.group_name, g.description, g.is_active, g.allowed_models, g.allowed_routes,
                             p.policy_name, p.daily_token_limit, p.monthly_token_limit, p.over_limit_action, p.fallback_model
                    ORDER BY g.group_name
                    """
                )
                return [dict(row) for row in rows]

        except Exception as e:
            logger.error(f"Error fetching all groups: {e}")
            return []

    async def create_group(
        self,
        group_name: str,
        description: str,
        policy_id: Optional[int] = None,
        allowed_models: Optional[List[str]] = None,
        allowed_routes: Optional[List[str]] = None
    ) -> Optional[str]:
        """
        Create a new group.

        Args:
            group_name: Unique group name
            description: Group description
            policy_id: ID of usage policy (optional)
            allowed_models: List of allowed model names (empty = all allowed)
            allowed_routes: List of allowed API routes (empty = all allowed)

        Returns:
            group_id (int BIGINT) if created successfully, None on error
        """
        try:
            import json
            allowed_models_json = json.dumps(allowed_models or [])
            allowed_routes_json = json.dumps(allowed_routes or [])

            async with self.pool.acquire() as conn:
                group_id = await conn.fetchval(
                    """
                    INSERT INTO groups (group_name, description, policy_id, allowed_models, allowed_routes)
                    VALUES ($1, $2, $3, $4::jsonb, $5::jsonb)
                    RETURNING id
                    """,
                    group_name,
                    description,
                    policy_id,
                    allowed_models_json,
                    allowed_routes_json,
                    timeout=1.0
                )
                logger.info(f"Created group: {group_name} (id={group_id})")
                return group_id  # Return int

        except Exception as e:
            logger.error(f"Error creating group {group_name}: {e}")
            return None

    async def update_group(
        self,
        group_id: int,
        description: Optional[str] = None,
        policy_id: Optional[int] = None,
        allowed_models: Optional[List[str]] = None,
        allowed_routes: Optional[List[str]] = None
    ) -> bool:
        """
        Update group information.

        Args:
            group_id: Group UUID
            description: New description (optional)
            policy_id: New policy ID (optional)
            allowed_models: New allowed models list (optional)
            allowed_routes: New allowed routes list (optional)

        Returns:
            True if updated successfully
        """
        try:
            import json

            # Build dynamic UPDATE query based on provided parameters
            updates = []
            params = []
            param_idx = 1

            if description is not None:
                updates.append(f"description = ${param_idx}")
                params.append(description)
                param_idx += 1

            if policy_id is not None:
                updates.append(f"policy_id = ${param_idx}")
                params.append(policy_id)
                param_idx += 1

            if allowed_models is not None:
                updates.append(f"allowed_models = ${param_idx}::jsonb")
                params.append(json.dumps(allowed_models))
                param_idx += 1

            if allowed_routes is not None:
                updates.append(f"allowed_routes = ${param_idx}::jsonb")
                params.append(json.dumps(allowed_routes))
                param_idx += 1

            if not updates:
                logger.warning(f"No updates provided for group {group_id}")
                return False

            updates.append(f"updated_at = CURRENT_TIMESTAMP")
            params.append(group_id)

            query = f"""
                UPDATE groups
                SET {', '.join(updates)}
                WHERE id = ${param_idx}
            """

            async with self.pool.acquire() as conn:
                result = await conn.execute(query, *params, timeout=1.0)

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.info(f"Updated group {group_id}")
                    return True
                else:
                    logger.warning(f"Group {group_id} not found")
                    return False

        except Exception as e:
            logger.error(f"Error updating group {group_id}: {e}")
            return False

    async def delete_group(self, group_id: str) -> bool:
        """
        Delete group.

        Note: This will set group_id to NULL for all users in the group.

        Args:
            group_id: Group UUID to delete

        Returns:
            True if deleted successfully
        """
        try:
            async with self.pool.acquire() as conn:
                # CRITICAL FIX: Wrap in transaction for atomicity
                # Without this, if DELETE fails, users are left teamless but group still exists
                async with conn.transaction():
                    # First, remove group_id from all users
                    await conn.execute(
                        """
                        UPDATE users
                        SET group_id = NULL
                        WHERE group_id = $1
                        """,
                        group_id,
                        timeout=1.0
                    )

                    # Then delete the group
                    result = await conn.execute(
                        """
                        DELETE FROM groups
                        WHERE id = $1
                        """,
                        group_id,
                        timeout=1.0
                    )

                    rows_affected = int(result.split()[-1]) if result else 0

                    if rows_affected > 0:
                        logger.info(f"Deleted group {group_id}")
                        return True
                    else:
                        logger.warning(f"Group {group_id} not found")
                        return False

        except Exception as e:
            logger.error(f"Error deleting group {group_id}: {e}")
            return False

    async def add_user_to_group(self, user_id: str, group_id: str, role: str = "user") -> bool:
        """
        Add user to a group with specified role.

        Args:
            user_id: User UUID
            group_id: Group UUID
            role: User role in the system ('user', 'team_admin', 'sys_admin')

        Returns:
            True if assigned successfully
        """
        try:
            async with self.pool.acquire() as conn:
                result = await conn.execute(
                    """
                    UPDATE users
                    SET group_id = $1,
                        role = $2,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $3
                    """,
                    group_id,
                    role,
                    user_id,
                    timeout=1.0
                )

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.info(f"Added user {user_id} to group {group_id} with role {role}")
                    return True
                else:
                    logger.warning(f"User {user_id} not found")
                    return False

        except Exception as e:
            logger.error(f"Error adding user {user_id} to group {group_id}: {e}")
            return False

    async def remove_user_from_group(self, user_id: str) -> bool:
        """
        Remove user from their current group.

        Args:
            user_id: User UUID

        Returns:
            True if removed successfully
        """
        try:
            async with self.pool.acquire() as conn:
                result = await conn.execute(
                    """
                    UPDATE users
                    SET group_id = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1
                    """,
                    user_id,
                    timeout=1.0
                )

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.info(f"Removed user {user_id} from group")
                    return True
                else:
                    logger.warning(f"User {user_id} not found")
                    return False

        except Exception as e:
            logger.error(f"Error removing user {user_id} from group: {e}")
            return False

    async def get_group_members(self, group_id: str) -> List[Dict[str, Any]]:
        """
        Get all members of a group.

        Args:
            group_id: Group UUID

        Returns:
            List of user dicts with role information
        """
        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch(
                    """
                    SELECT
                        u.id as user_id,
                        u.username,
                        u.email,
                        u.name,
                        u.role,
                        u.is_active,
                        u.created_at
                    FROM users u
                    WHERE u.group_id = $1
                    ORDER BY u.role DESC, u.username
                    """,
                    group_id,
                    timeout=1.0
                )
                return [dict(row) for row in rows]

        except Exception as e:
            logger.error(f"Error fetching group members for {group_id}: {e}")
            return []

    async def get_daily_group_usage(self, group_id: str, date_str: str) -> int:
        """
        Query today's accumulated token usage for a group from database.

        This is called during Cold Start (Redis key missing).

        Args:
            group_id: Group identifier
            date_str: Date string in YYYYMMDD format

        Returns:
            Total tokens used today by the group
        """
        try:
            date_obj = datetime.strptime(date_str, "%Y%m%d").replace(tzinfo=timezone.utc)
            start_of_day = date_obj
            # Use next day midnight for proper time range (FIXED: 23:59:59.999 included)
            next_day = start_of_day + timedelta(days=1)

            async with self.pool.acquire() as conn:
                result = await conn.fetchval(
                    """
                    SELECT COALESCE(SUM(total_tokens), 0)
                    FROM token_usage_logs
                    WHERE group_id = $1
                      AND created_at >= $2
                      AND created_at < $3
                    """,
                    group_id,
                    start_of_day,
                    next_day,  # Fixed: now includes last second of day
                    timeout=0.1
                )

                logger.info(
                    f"Cold Start: Fetched daily usage for group={group_id}, "
                    f"date={date_str}, usage={result}"
                )

                return int(result) if result else 0

        except asyncpg.exceptions.QueryCanceledError:
            logger.error(f"Query timeout for group={group_id}, date={date_str}")
            return 0
        except Exception as e:
            logger.error(f"Error fetching daily group usage for group={group_id}: {e}")
            return 0

    async def check_group_model_access(self, group_id: str, model_name: str) -> bool:
        """
        Check if group has access to the specified model.

        Args:
            group_id: Group UUID
            model_name: Model name to check

        Returns:
            True if group can access the model, False otherwise
        """
        try:
            async with self.pool.acquire() as conn:
                allowed_models = await conn.fetchval(
                    """
                    SELECT allowed_models
                    FROM groups
                    WHERE id = $1
                    """,
                    group_id,
                    timeout=0.1
                )

                if not allowed_models:
                    # Empty list or NULL = all models allowed
                    return True

                # Check if model is in the allowed list
                return model_name in allowed_models

        except Exception as e:
            logger.error(f"Error checking model access for group {group_id}: {e}")
            # Fail-open: allow access on error
            return True

    async def check_group_route_access(self, group_id: str, route_path: str) -> bool:
        """
        Check if group has access to the specified API route.

        Args:
            group_id: Group UUID
            route_path: API route path to check (e.g., "/v1/chat/completions")

        Returns:
            True if group can access the route, False otherwise
        """
        try:
            async with self.pool.acquire() as conn:
                allowed_routes = await conn.fetchval(
                    """
                    SELECT allowed_routes
                    FROM groups
                    WHERE id = $1
                    """,
                    group_id,
                    timeout=0.1
                )

                if not allowed_routes:
                    # Empty list or NULL = all routes allowed
                    return True

                # Check if route is in the allowed list
                return route_path in allowed_routes

        except Exception as e:
            logger.error(f"Error checking route access for group {group_id}: {e}")
            # Fail-open: allow access on error
            return True

    # ========================================================================
    # User Auto-Provisioning (SSO Integration)
    # ========================================================================

    async def auto_provision_user(
        self,
        user_id: str,
        email: str,
        name: str,
        group_name: Optional[str] = None,
        role: str = "user",
        username: Optional[str] = None
    ) -> bool:
        """
        Auto-provision user from SSO login.

        Creates or updates user with group assignment and role.
        If group doesn't exist, creates it with default policy.

        Args:
            user_id: User identifier (sub from SSO - unique ID)
            email: User email
            name: User display name
            group_name: Group name from SSO claims
            role: User role (user, team_admin, sys_admin)
            username: Username from SSO (preferred_username - human-readable)

        Returns:
            True if provisioned successfully
        """
        try:
            async with self.pool.acquire() as conn:
                # CRITICAL FIX: Wrap in transaction to prevent race conditions
                # Without this, concurrent SSO logins can create duplicate groups
                async with conn.transaction():
                    # Step 1: Find or create group
                    group_id = None
                    if group_name:
                        group_id = await conn.fetchval(
                            """
                            SELECT id FROM groups WHERE group_name = $1
                            """,
                            group_name,
                            timeout=1.0
                        )

                        if not group_id:
                            # Auto-create group with default policy
                            # ON CONFLICT DO NOTHING handles race condition
                            group_id = await conn.fetchval(
                                """
                                INSERT INTO groups (group_name, description)
                                VALUES ($1, $2)
                                ON CONFLICT (group_name) DO UPDATE
                                SET group_name = EXCLUDED.group_name
                                RETURNING id
                                """,
                                group_name,
                                f"Auto-created from SSO for {group_name}",
                                timeout=1.0
                            )
                            logger.info(f"Auto-created group: {group_name} (id={group_id})")

                    # Step 2: Check if user exists (by email - unique identifier)
                    existing_user = await conn.fetchval(
                        """
                        SELECT id FROM users WHERE email = $1
                        """,
                        email,
                        timeout=1.0
                    )

                    if existing_user:
                        # Update existing user (including username in case it changed)
                        await conn.execute(
                            """
                            UPDATE users
                            SET username = $1,
                                name = $2,
                                group_id = $3,
                                role = $4,
                                updated_at = CURRENT_TIMESTAMP
                            WHERE email = $5
                            """,
                            username or user_id,  # Use username if provided, fallback to user_id
                            name,
                            group_id,
                            role,
                            email,
                            timeout=1.0
                        )
                        logger.info(f"Updated SSO user: {email} (username={username}) → group={group_name}, role={role}")
                    else:
                        # Create new user with temporary API key hash (will be replaced when user generates API key)
                        import hashlib
                        temp_api_key_hash = hashlib.sha256(f"sso-{user_id}-{email}".encode()).hexdigest()

                        await conn.execute(
                            """
                            INSERT INTO users (username, email, name, group_id, role, api_key_hash, is_active)
                            VALUES ($1, $2, $3, $4, $5, $6, TRUE)
                            """,
                            username or user_id,  # Use username if provided, fallback to user_id
                            email,
                            name,
                            group_id,
                            role,
                            temp_api_key_hash,
                            timeout=1.0
                        )
                        logger.info(f"Created SSO user: {email} (username={username}) → group={group_name}, role={role}")

                    return True

        except Exception as e:
            logger.error(f"Error auto-provisioning user {user_id}: {e}")
            return False

    async def get_or_create_group(self, group_name: str, description: str = "") -> Optional[str]:
        """
        Get existing group or create new one.

        Args:
            group_name: Group name
            description: Group description (used if creating new group)

        Returns:
            group_id (int BIGINT) if successful, None on error
        """
        try:
            async with self.pool.acquire() as conn:
                # Try to find existing group
                group_id = await conn.fetchval(
                    """
                    SELECT id FROM groups WHERE group_name = $1
                    """,
                    group_name,
                    timeout=0.1
                )

                if group_id:
                    return group_id  # Return int

                # Create new group
                group_id = await conn.fetchval(
                    """
                    INSERT INTO groups (group_name, description)
                    VALUES ($1, $2)
                    RETURNING id
                    """,
                    group_name,
                    description or f"Auto-created for {group_name}",
                    timeout=1.0
                )

                logger.info(f"Created new group: {group_name} (id={group_id})")
                return group_id  # Return int

        except Exception as e:
            logger.error(f"Error getting/creating group {group_name}: {e}")
            return None

    # ========================================================================
    # Policy Management (for Admin Panel)
    # ========================================================================

    async def get_all_policies(self) -> List[Dict[str, Any]]:
        """
        Fetch all usage policies for admin panel.

        Returns:
            List of policy dicts
        """
        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch(
                    """
                    SELECT
                        id as policy_id,
                        policy_name,
                        use_daily_limit,
                        use_monthly_limit,
                        daily_token_limit,
                        monthly_token_limit,
                        over_limit_action,
                        fallback_model,
                        created_at,
                        updated_at
                    FROM usage_policies
                    ORDER BY policy_name
                    """
                )
                return [dict(row) for row in rows]

        except Exception as e:
            logger.error(f"Error fetching policies: {e}")
            return []

    async def get_policy_by_id(self, policy_id: int) -> Optional[Dict[str, Any]]:
        """
        Get policy by ID.

        Args:
            policy_id: Policy ID

        Returns:
            Policy dict or None
        """
        try:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow(
                    """
                    SELECT
                        id as policy_id,
                        policy_name,
                        use_daily_limit,
                        use_monthly_limit,
                        daily_token_limit,
                        monthly_token_limit,
                        over_limit_action,
                        fallback_model
                    FROM usage_policies
                    WHERE id = $1
                    """,
                    policy_id,
                    # timeout inherited from pool command_timeout
                )
                return dict(row) if row else None

        except Exception as e:
            logger.error(f"Error fetching policy {policy_id}: {e}")
            return None

    async def create_policy(
        self,
        policy_name: str,
        daily_token_limit: int,
        monthly_token_limit: int,
        over_limit_action: str,
        fallback_model: str = None
    ) -> Optional[int]:
        """
        Create a new usage policy.

        Args:
            policy_name: Unique policy name
            daily_token_limit: Daily token limit
            monthly_token_limit: Monthly token limit
            over_limit_action: 'BLOCK' or 'FALLBACK'
            fallback_model: Model to fallback to (required if action=FALLBACK)

        Returns:
            policy_id if created successfully
        """
        try:
            async with self.pool.acquire() as conn:
                policy_id = await conn.fetchval(
                    """
                    INSERT INTO usage_policies (
                        policy_name,
                        use_daily_limit,
                        use_monthly_limit,
                        daily_token_limit,
                        monthly_token_limit,
                        over_limit_action,
                        fallback_model
                    )
                    VALUES ($1, TRUE, TRUE, $2, $3, $4, $5)
                    RETURNING id
                    """,
                    policy_name,
                    daily_token_limit,
                    monthly_token_limit,
                    over_limit_action,
                    fallback_model,
                    timeout=1.0
                )
                logger.info(f"Created policy: {policy_name} (id={policy_id})")
                return policy_id

        except Exception as e:
            logger.error(f"Error creating policy {policy_name}: {e}")
            return None

    async def update_policy(
        self,
        policy_id: int,
        daily_token_limit: int,
        monthly_token_limit: int,
        over_limit_action: str,
        fallback_model: str = None
    ) -> bool:
        """
        Update usage policy.

        Args:
            policy_id: Policy ID to update
            daily_token_limit: New daily limit
            monthly_token_limit: New monthly limit
            over_limit_action: 'BLOCK' or 'FALLBACK'
            fallback_model: Fallback model (if FALLBACK)

        Returns:
            True if updated successfully
        """
        try:
            async with self.pool.acquire() as conn:
                result = await conn.execute(
                    """
                    UPDATE usage_policies
                    SET daily_token_limit = $1,
                        monthly_token_limit = $2,
                        over_limit_action = $3,
                        fallback_model = $4,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $5
                    """,
                    daily_token_limit,
                    monthly_token_limit,
                    over_limit_action,
                    fallback_model,
                    policy_id,
                    timeout=1.0
                )

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.info(f"Updated policy {policy_id}")
                    return True
                else:
                    logger.warning(f"Policy {policy_id} not found")
                    return False

        except Exception as e:
            logger.error(f"Error updating policy {policy_id}: {e}")
            return False

    async def delete_policy(self, policy_id: int) -> bool:
        """
        Delete usage policy.

        Note: Will fail if policy is in use by agents/users (FK constraint)

        Args:
            policy_id: Policy ID to delete

        Returns:
            True if deleted successfully
        """
        try:
            async with self.pool.acquire() as conn:
                result = await conn.execute(
                    """
                    DELETE FROM usage_policies
                    WHERE id = $1
                    """,
                    policy_id,
                    timeout=1.0
                )

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.info(f"Deleted policy {policy_id}")
                    return True
                else:
                    logger.warning(f"Policy {policy_id} not found")
                    return False

        except Exception as e:
            logger.error(f"Error deleting policy {policy_id}: {e}")
            return False

    # ========================================================================
    # Admin Operations (Kill Switch for UC 2.2)
    # ========================================================================

    async def block_user(self, user_id: str) -> bool:
        """
        Block user by setting is_active = FALSE

        Use case: Admin kill switch for malicious users (UC 2.2)

        Args:
            user_id: User UUID to block

        Returns:
            True if user was blocked, False otherwise
        """
        try:
            async with self.pool.acquire() as conn:
                result = await conn.execute(
                    """
                    UPDATE users
                    SET is_active = FALSE,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1
                      AND is_active = TRUE
                    """,
                    user_id,
                    timeout=1.0
                )

                # Check if any row was updated
                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.warning(f"User blocked: {user_id}")
                    return True
                else:
                    logger.info(f"User {user_id} already inactive or not found")
                    return False

        except Exception as e:
            logger.error(f"Error blocking user {user_id}: {e}")
            return False

    async def unblock_user(self, user_id: str) -> bool:
        """
        Unblock user by setting is_active = TRUE

        Args:
            user_id: User UUID to unblock

        Returns:
            True if user was unblocked, False otherwise
        """
        try:
            async with self.pool.acquire() as conn:
                result = await conn.execute(
                    """
                    UPDATE users
                    SET is_active = TRUE,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1
                      AND is_active = FALSE
                    """,
                    user_id,
                    timeout=1.0
                )

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.info(f"User unblocked: {user_id}")
                    return True
                else:
                    logger.info(f"User {user_id} already active or not found")
                    return False

        except Exception as e:
            logger.error(f"Error unblocking user {user_id}: {e}")
            return False

    async def update_user_policy(self, user_id: str, daily_limit: int) -> bool:
        """
        Update user's daily token limit (for UC 2.1)

        Note: After calling this, you MUST invalidate Redis cache!

        Args:
            user_id: User UUID
            daily_limit: New daily token limit

        Returns:
            True if updated successfully
        """
        try:
            async with self.pool.acquire() as conn:
                # Find user's policy or create new one
                policy_id = await conn.fetchval(
                    """
                    SELECT policy_id FROM users WHERE id = $1
                    """,
                    user_id,
                    timeout=1.0
                )

                if policy_id:
                    # Update existing policy
                    await conn.execute(
                        """
                        UPDATE usage_policies
                        SET daily_token_limit = $1,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = $2
                        """,
                        daily_limit,
                        policy_id,
                        timeout=1.0
                    )
                else:
                    # Create new policy for user
                    new_policy_id = await conn.fetchval(
                        """
                        INSERT INTO usage_policies (
                            policy_name,
                            use_daily_limit,
                            daily_token_limit,
                            over_limit_action
                        )
                        VALUES ($1, TRUE, $2, 'BLOCK')
                        RETURNING id
                        """,
                        f"user_{user_id}_custom",
                        daily_limit,
                        timeout=1.0
                    )

                    # Assign policy to user
                    await conn.execute(
                        """
                        UPDATE users
                        SET policy_id = $1,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = $2
                        """,
                        new_policy_id,
                        user_id,
                        timeout=1.0
                    )

                logger.info(f"Updated daily limit for user {user_id}: {daily_limit}")
                return True

        except Exception as e:
            logger.error(f"Error updating user policy for {user_id}: {e}")
            return False

    # ========================================================================
    # Health Check
    # ========================================================================

    async def health_check(self) -> bool:
        """Check database connection health."""
        try:
            async with self.pool.acquire() as conn:
                await conn.fetchval("SELECT 1", timeout=1.0)
            return True
        except Exception as e:
            logger.error(f"Database health check failed: {e}")
            return False

    # ========================================================================
    # Hierarchical Group Methods (Requirement #1-7 Implementation)
    # ========================================================================

    async def get_group_ancestors(self, group_id: str) -> List[Dict[str, Any]]:
        """
        Get all ancestor groups (bottom-up) for policy resolution.

        Returns list ordered from child to root:
        [child_group, parent_group, grandparent_group, ...]

        Args:
            group_id: Group UUID

        Returns:
            List of ancestor groups with policy info
        """
        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch(
                    """
                    SELECT group_id, group_name, policy_id, depth
                    FROM get_ancestor_groups($1)
                    """,
                    group_id,
                    timeout=0.1
                )
                return [dict(row) for row in rows]
        except Exception as e:
            logger.error(f"Error fetching ancestors for group {group_id}: {e}")
            return []

    async def get_group_descendants(self, group_id: str) -> List[Dict[str, Any]]:
        """
        Get all descendant groups (top-down) for cumulative usage calculation.

        Returns list ordered from parent to leaf:
        [parent_group, child_group_1, child_group_2, ...]

        Args:
            group_id: Group UUID

        Returns:
            List of descendant groups
        """
        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch(
                    """
                    SELECT group_id, group_name, depth
                    FROM get_descendant_groups($1)
                    """,
                    group_id,
                    timeout=0.1
                )
                return [dict(row) for row in rows]
        except Exception as e:
            logger.error(f"Error fetching descendants for group {group_id}: {e}")
            return []

    async def get_allowed_models_union(self, user_id: str) -> List[str]:
        """
        Get union of allowed_models from all ancestor groups + user's group.

        Implements requirement #5: Model union from all ancestors.

        Args:
            user_id: User UUID

        Returns:
            List of allowed model names (union of all ancestor groups)
        """
        try:
            async with self.pool.acquire() as conn:
                result = await conn.fetchval(
                    """
                    SELECT get_allowed_models_union($1)
                    """,
                    user_id,
                    timeout=0.1
                )

                if result:
                    # Result is JSONB, convert to list
                    import json
                    return json.loads(result) if isinstance(result, str) else result
                return []
        except Exception as e:
            logger.error(f"Error getting allowed models union for user {user_id}: {e}")
            return []

    async def get_cumulative_group_usage(
        self,
        group_id: str,
        date_str: str
    ) -> int:
        """
        Get cumulative token usage for group + all descendant groups.

        Implements requirement #4: Cumulative calculation.

        Args:
            group_id: Group UUID
            date_str: Date string in YYYYMMDD format

        Returns:
            Total tokens used by group and all descendants
        """
        try:
            date_obj = datetime.strptime(date_str, "%Y%m%d").replace(tzinfo=timezone.utc)
            start_of_day = date_obj
            next_day = start_of_day + timedelta(days=1)

            async with self.pool.acquire() as conn:
                result = await conn.fetchval(
                    """
                    SELECT get_cumulative_group_usage($1, $2, $3)
                    """,
                    group_id,
                    start_of_day,
                    next_day,
                    timeout=0.1
                )

                return int(result) if result else 0
        except Exception as e:
            logger.error(f"Error getting cumulative usage for group {group_id}: {e}")
            return 0

    async def validate_group_depth(self, parent_group_id: Optional[str]) -> int:
        """
        Validate that adding a child to parent_group_id won't exceed max depth (5 levels).

        Application-level validation as required (#7).

        Args:
            parent_group_id: Parent group UUID (None for root)

        Returns:
            Depth level of the new group (0-4)

        Raises:
            ValueError: If depth would exceed 4 (5 levels total: 0-4)
        """
        if parent_group_id is None:
            return 0  # Root group

        try:
            async with self.pool.acquire() as conn:
                parent_depth = await conn.fetchval(
                    """
                    SELECT depth_level FROM groups WHERE id = $1
                    """,
                    parent_group_id,
                    timeout=0.1
                )

                if parent_depth is None:
                    raise ValueError(f"Parent group {parent_group_id} not found")

                new_depth = parent_depth + 1

                if new_depth > 4:
                    raise ValueError(
                        f"Maximum group depth (5 levels) would be exceeded. "
                        f"Parent depth={parent_depth}, new depth would be={new_depth}"
                    )

                return new_depth
        except asyncpg.exceptions.QueryCanceledError:
            logger.error(f"Query timeout validating depth for parent={parent_group_id}")
            raise ValueError("Timeout validating group depth")
        except Exception as e:
            logger.error(f"Error validating group depth: {e}")
            raise

    async def create_hierarchical_group(
        self,
        group_name: str,
        description: str,
        parent_group_id: Optional[str] = None,
        policy_id: Optional[int] = None,
        allowed_models: Optional[List[str]] = None,
        allowed_routes: Optional[List[str]] = None
    ) -> Optional[str]:
        """
        Create a new group with hierarchy support.

        Validates depth before creating. Implements requirement #1 (name unique within parent).

        Args:
            group_name: Group name (unique within parent, not globally)
            description: Group description
            parent_group_id: Parent group ID (int BIGINT, None for root)
            policy_id: ID of usage policy (optional)
            allowed_models: List of allowed model names (empty = all allowed)
            allowed_routes: List of allowed API routes (empty = all allowed)

        Returns:
            group_id (int BIGINT) if created successfully, None on error

        Raises:
            ValueError: If depth would exceed maximum
        """
        try:
            # Validate depth (application-level check - requirement #7)
            depth_level = await self.validate_group_depth(parent_group_id)

            import json
            allowed_models_json = json.dumps(allowed_models or [])
            allowed_routes_json = json.dumps(allowed_routes or [])

            async with self.pool.acquire() as conn:
                group_id = await conn.fetchval(
                    """
                    INSERT INTO groups (
                        group_name, description, parent_group_id,
                        policy_id, allowed_models, allowed_routes
                    )
                    VALUES ($1, $2, $3, $4, $5::jsonb, $6::jsonb)
                    RETURNING id
                    """,
                    group_name,
                    description,
                    parent_group_id,
                    policy_id,
                    allowed_models_json,
                    allowed_routes_json,
                    timeout=1.0
                )

                logger.info(
                    f"Created hierarchical group: {group_name} "
                    f"(id={group_id}, parent={parent_group_id}, depth={depth_level})"
                )
                return group_id  # Return int

        except ValueError as e:
            logger.error(f"Validation error creating group {group_name}: {e}")
            raise
        except Exception as e:
            logger.error(f"Error creating hierarchical group {group_name}: {e}")
            return None

    async def update_hierarchical_group(
        self,
        group_id: str,
        group_name: Optional[str] = None,
        description: Optional[str] = None,
        parent_group_id: Optional[str] = None,
        policy_id: Optional[int] = None,
        allowed_models: Optional[List[str]] = None,
        allowed_routes: Optional[List[str]] = None
    ) -> bool:
        """
        Update group with hierarchy support.

        If parent_group_id is changed, validates new depth.

        Args:
            group_id: Group UUID
            group_name: New group name (optional)
            description: New description (optional)
            parent_group_id: New parent group UUID (optional)
            policy_id: New policy ID (optional)
            allowed_models: New allowed models list (optional)
            allowed_routes: New allowed routes list (optional)

        Returns:
            True if updated successfully

        Raises:
            ValueError: If new parent would exceed max depth
        """
        try:
            import json

            # If changing parent, validate depth
            if parent_group_id is not None:
                await self.validate_group_depth(parent_group_id)

            # Build dynamic UPDATE query
            updates = []
            params = []
            param_idx = 1

            if group_name is not None:
                updates.append(f"group_name = ${param_idx}")
                params.append(group_name)
                param_idx += 1

            if description is not None:
                updates.append(f"description = ${param_idx}")
                params.append(description)
                param_idx += 1

            if parent_group_id is not None:
                updates.append(f"parent_group_id = ${param_idx}")
                params.append(parent_group_id)
                param_idx += 1

            if policy_id is not None:
                updates.append(f"policy_id = ${param_idx}")
                params.append(policy_id)
                param_idx += 1

            if allowed_models is not None:
                updates.append(f"allowed_models = ${param_idx}::jsonb")
                params.append(json.dumps(allowed_models))
                param_idx += 1

            if allowed_routes is not None:
                updates.append(f"allowed_routes = ${param_idx}::jsonb")
                params.append(json.dumps(allowed_routes))
                param_idx += 1

            if not updates:
                logger.warning(f"No updates provided for group {group_id}")
                return False

            updates.append(f"updated_at = CURRENT_TIMESTAMP")
            params.append(group_id)

            query = f"""
                UPDATE groups
                SET {', '.join(updates)}
                WHERE id = ${param_idx}
            """

            async with self.pool.acquire() as conn:
                result = await conn.execute(query, *params, timeout=1.0)

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.info(f"Updated hierarchical group {group_id}")
                    return True
                else:
                    logger.warning(f"Group {group_id} not found")
                    return False

        except ValueError as e:
            logger.error(f"Validation error updating group {group_id}: {e}")
            raise
        except Exception as e:
            logger.error(f"Error updating hierarchical group {group_id}: {e}")
            return False

    # ========================================================================
    # Model Transformation Policy Methods (Migration 004)
    # ========================================================================

    async def get_period_key(self, period_type: str, at_time: Optional[datetime] = None) -> str:
        """
        Generate Redis key suffix for model usage tracking.

        Args:
            period_type: 'daily', 'weekly', or 'monthly'
            at_time: Timestamp (defaults to now)

        Returns:
            Period key string (e.g., '20260414', '2026W15', '202604')

        Examples:
            daily   → '20260414'
            weekly  → '2026W15' (ISO week, Monday-based)
            monthly → '202604'
        """
        try:
            if at_time is None:
                at_time = datetime.now(timezone.utc)

            async with self.pool.acquire() as conn:
                result = await conn.fetchval(
                    """
                    SELECT get_model_usage_period_key($1, $2)
                    """,
                    period_type,
                    at_time,
                    timeout=0.1
                )
                return result

        except Exception as e:
            logger.error(f"Error getting period key for {period_type}: {e}")
            # Fallback to Python calculation
            if period_type == 'daily':
                return at_time.strftime('%Y%m%d')
            elif period_type == 'weekly':
                week_num = at_time.isocalendar()[1]
                return f"{at_time.year}W{week_num:02d}"
            elif period_type == 'monthly':
                return at_time.strftime('%Y%m')
            else:
                raise ValueError(f"Invalid period_type: {period_type}")

    # ========================================================================
    # Model Management (Admin Dashboard)
    # ========================================================================

    async def get_all_models(self) -> List[Dict[str, Any]]:
        """
        Get all LLM models for admin dashboard.

        Returns:
            List of model dictionaries with all fields
        """
        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch(
                    """
                    SELECT
                        id,
                        model_name,
                        provider,
                        litellm_model,
                        api_base,
                        api_key_env,
                        api_key_required,
                        max_tokens,
                        max_output_tokens,
                        input_cost_per_token,
                        output_cost_per_token,
                        supports_function_calling,
                        supports_vision,
                        supports_streaming,
                        is_active,
                        description,
                        tags,
                        created_at,
                        updated_at
                    FROM llm_models
                    ORDER BY provider, model_name
                    """,
                    timeout=1.0
                )
                return [dict(row) for row in rows]

        except Exception as e:
            logger.error(f"Error getting all models: {e}")
            return []

    async def get_model_by_id(self, model_id: int) -> Optional[Dict[str, Any]]:
        """
        Get single model by ID.

        Args:
            model_id: Model ID

        Returns:
            Model dictionary or None if not found
        """
        try:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow(
                    """
                    SELECT
                        id,
                        model_name,
                        provider,
                        litellm_model,
                        api_base,
                        api_key_env,
                        api_key_required,
                        max_tokens,
                        max_output_tokens,
                        input_cost_per_token,
                        output_cost_per_token,
                        supports_function_calling,
                        supports_vision,
                        supports_streaming,
                        is_active,
                        description,
                        tags,
                        created_at,
                        updated_at
                    FROM llm_models
                    WHERE id = $1
                    """,
                    model_id,
                    timeout=1.0
                )
                return dict(row) if row else None

        except Exception as e:
            logger.error(f"Error getting model {model_id}: {e}")
            return None

    async def create_model(
        self,
        model_name: str,
        provider: str,
        litellm_model: str,
        api_base: Optional[str] = None,
        api_key_env: Optional[str] = None,
        api_key_required: bool = True,
        max_tokens: int = 128000,
        max_output_tokens: Optional[int] = None,
        input_cost_per_token: float = 0.0,
        output_cost_per_token: float = 0.0,
        supports_function_calling: bool = False,
        supports_vision: bool = False,
        supports_streaming: bool = True,
        is_active: bool = True,
        description: Optional[str] = None,
        tags: Optional[List[str]] = None
    ) -> Optional[int]:
        """
        Create new LLM model.

        Args:
            model_name: Model name (e.g., "claude-opus-4")
            provider: Provider name (e.g., "anthropic")
            litellm_model: LiteLLM model ID
            api_base: Optional API base URL
            api_key_env: Environment variable name for API key
            api_key_required: Whether API key is required
            max_tokens: Maximum context tokens
            max_output_tokens: Maximum output tokens
            input_cost_per_token: Input cost (USD per token)
            output_cost_per_token: Output cost (USD per token)
            supports_function_calling: Function calling support
            supports_vision: Vision/image support
            supports_streaming: Streaming support
            is_active: Whether model is active
            description: Optional description
            tags: Optional tags list

        Returns:
            Created model ID or None on error
        """
        try:
            async with self.pool.acquire() as conn:
                model_id = await conn.fetchval(
                    """
                    INSERT INTO llm_models (
                        model_name,
                        provider,
                        litellm_model,
                        api_base,
                        api_key_env,
                        api_key_required,
                        max_tokens,
                        max_output_tokens,
                        input_cost_per_token,
                        output_cost_per_token,
                        supports_function_calling,
                        supports_vision,
                        supports_streaming,
                        is_active,
                        description,
                        tags,
                        created_at,
                        updated_at
                    ) VALUES (
                        $1, $2, $3, $4, $5, $6, $7, $8, $9, $10,
                        $11, $12, $13, $14, $15, $16, NOW(), NOW()
                    )
                    RETURNING id
                    """,
                    model_name,
                    provider,
                    litellm_model,
                    api_base,
                    api_key_env,
                    api_key_required,
                    max_tokens,
                    max_output_tokens,
                    input_cost_per_token,
                    output_cost_per_token,
                    supports_function_calling,
                    supports_vision,
                    supports_streaming,
                    is_active,
                    description,
                    tags,
                    timeout=1.0
                )

                logger.info(f"Created model: {model_name} (ID: {model_id})")
                return model_id

        except Exception as e:
            logger.error(f"Error creating model {model_name}: {e}")
            return None

    async def update_model(
        self,
        model_id: int,
        model_name: Optional[str] = None,
        provider: Optional[str] = None,
        litellm_model: Optional[str] = None,
        api_base: Optional[str] = None,
        api_key_env: Optional[str] = None,
        api_key_required: Optional[bool] = None,
        max_tokens: Optional[int] = None,
        max_output_tokens: Optional[int] = None,
        input_cost_per_token: Optional[float] = None,
        output_cost_per_token: Optional[float] = None,
        supports_function_calling: Optional[bool] = None,
        supports_vision: Optional[bool] = None,
        supports_streaming: Optional[bool] = None,
        is_active: Optional[bool] = None,
        description: Optional[str] = None,
        tags: Optional[List[str]] = None
    ) -> bool:
        """
        Update existing model (only updates provided fields).

        Args:
            model_id: Model ID to update
            (other args): Optional fields to update

        Returns:
            True if updated successfully
        """
        try:
            # Build dynamic UPDATE query for provided fields only
            update_fields = []
            params = []
            param_count = 1

            if model_name is not None:
                update_fields.append(f"model_name = ${param_count}")
                params.append(model_name)
                param_count += 1

            if provider is not None:
                update_fields.append(f"provider = ${param_count}")
                params.append(provider)
                param_count += 1

            if litellm_model is not None:
                update_fields.append(f"litellm_model = ${param_count}")
                params.append(litellm_model)
                param_count += 1

            if api_base is not None:
                update_fields.append(f"api_base = ${param_count}")
                params.append(api_base)
                param_count += 1

            if api_key_env is not None:
                update_fields.append(f"api_key_env = ${param_count}")
                params.append(api_key_env)
                param_count += 1

            if api_key_required is not None:
                update_fields.append(f"api_key_required = ${param_count}")
                params.append(api_key_required)
                param_count += 1

            if max_tokens is not None:
                update_fields.append(f"max_tokens = ${param_count}")
                params.append(max_tokens)
                param_count += 1

            if max_output_tokens is not None:
                update_fields.append(f"max_output_tokens = ${param_count}")
                params.append(max_output_tokens)
                param_count += 1

            if input_cost_per_token is not None:
                update_fields.append(f"input_cost_per_token = ${param_count}")
                params.append(input_cost_per_token)
                param_count += 1

            if output_cost_per_token is not None:
                update_fields.append(f"output_cost_per_token = ${param_count}")
                params.append(output_cost_per_token)
                param_count += 1

            if supports_function_calling is not None:
                update_fields.append(f"supports_function_calling = ${param_count}")
                params.append(supports_function_calling)
                param_count += 1

            if supports_vision is not None:
                update_fields.append(f"supports_vision = ${param_count}")
                params.append(supports_vision)
                param_count += 1

            if supports_streaming is not None:
                update_fields.append(f"supports_streaming = ${param_count}")
                params.append(supports_streaming)
                param_count += 1

            if is_active is not None:
                update_fields.append(f"is_active = ${param_count}")
                params.append(is_active)
                param_count += 1

            if description is not None:
                update_fields.append(f"description = ${param_count}")
                params.append(description)
                param_count += 1

            if tags is not None:
                update_fields.append(f"tags = ${param_count}")
                params.append(tags)
                param_count += 1

            if not update_fields:
                logger.warning(f"No fields to update for model {model_id}")
                return False

            # Always update timestamp
            update_fields.append("updated_at = NOW()")

            # Add model_id as last parameter
            params.append(model_id)

            query = f"""
                UPDATE llm_models
                SET {', '.join(update_fields)}
                WHERE id = ${param_count}
            """

            async with self.pool.acquire() as conn:
                result = await conn.execute(query, *params, timeout=1.0)

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.info(f"Updated model {model_id}")
                    return True
                else:
                    logger.warning(f"Model {model_id} not found")
                    return False

        except Exception as e:
            logger.error(f"Error updating model {model_id}: {e}")
            return False

    async def delete_model(self, model_id: int) -> bool:
        """
        Soft delete model (set is_active = FALSE).

        Soft delete preserves audit trail and prevents FK constraint violations.

        Args:
            model_id: Model ID to delete

        Returns:
            True if deleted successfully
        """
        try:
            async with self.pool.acquire() as conn:
                result = await conn.execute(
                    """
                    UPDATE llm_models
                    SET is_active = FALSE,
                        updated_at = NOW()
                    WHERE id = $1
                      AND is_active = TRUE
                    """,
                    model_id,
                    timeout=1.0
                )

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.info(f"Soft deleted model {model_id}")
                    return True
                else:
                    logger.warning(f"Model {model_id} not found or already deleted")
                    return False

        except Exception as e:
            logger.error(f"Error deleting model {model_id}: {e}")
            return False

    async def toggle_model_status(self, model_id: int) -> bool:
        """
        Toggle model is_active status (active ↔ inactive).

        Args:
            model_id: Model ID to toggle

        Returns:
            True if toggled successfully
        """
        try:
            async with self.pool.acquire() as conn:
                # Use NOT to flip boolean
                result = await conn.execute(
                    """
                    UPDATE llm_models
                    SET is_active = NOT is_active,
                        updated_at = NOW()
                    WHERE id = $1
                    """,
                    model_id,
                    timeout=1.0
                )

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.info(f"Toggled status for model {model_id}")
                    return True
                else:
                    logger.warning(f"Model {model_id} not found")
                    return False

        except Exception as e:
            logger.error(f"Error toggling model {model_id} status: {e}")
            return False

    async def trigger_config_rebuild(self) -> None:
        """
        Send PostgreSQL NOTIFY to trigger config.yaml rebuild.

        This notifies auto_sync_models.py listener to rebuild config.
        Used after model CRUD operations.
        """
        try:
            async with self.pool.acquire() as conn:
                await conn.execute(
                    """
                    NOTIFY llm_models_changed, '{"operation": "MANUAL_TRIGGER"}'
                    """,
                    timeout=0.5
                )
                logger.info("Sent config rebuild notification (llm_models_changed)")

        except Exception as e:
            logger.error(f"Error triggering config rebuild: {e}")

    # ========================================================================
    # DEPRECATED: Old batch logger methods (no longer used)
    # ========================================================================

    async def log_token_usage(self, *args, **kwargs):
        """
        DEPRECATED: Logging now goes through Vector → Kafka pipeline.

        Do not use this method in new code.
        """
        logger.warning(
            "log_token_usage() is deprecated. "
            "Use stdout JSON logging with Vector collector."
        )


# Global singleton instance
db_manager = EnterpriseDatabaseManager()
