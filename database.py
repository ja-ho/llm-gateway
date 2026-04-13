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
        2. Team's policy (if user belongs to a team)
        3. User's individual policy (if assigned)
        4. Default policy (unlimited)

        This is called during Cold Start to populate Redis cache.

        Returns:
            Policy dict with daily_token_limit, over_limit_action, fallback_model, agent_id, team_id, role
        """
        try:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow(
                    """
                    SELECT
                        COALESCE(agent_p.daily_token_limit, team_p.daily_token_limit, user_p.daily_token_limit, 0) as daily_token_limit,
                        COALESCE(agent_p.monthly_token_limit, team_p.monthly_token_limit, user_p.monthly_token_limit, 0) as monthly_token_limit,
                        COALESCE(agent_p.over_limit_action, team_p.over_limit_action, user_p.over_limit_action, 'BLOCK') as over_limit_action,
                        COALESCE(agent_p.fallback_model, team_p.fallback_model, user_p.fallback_model) as fallback_model,
                        u.agent_id,
                        a.agent_name,
                        a.agent_type,
                        u.team_id,
                        t.team_name,
                        t.allowed_models,
                        t.allowed_routes,
                        u.role
                    FROM users u
                    LEFT JOIN agents a ON u.agent_id = a.id
                    LEFT JOIN teams t ON u.team_id = t.id
                    LEFT JOIN usage_policies agent_p ON a.policy_id = agent_p.id
                    LEFT JOIN usage_policies team_p ON t.policy_id = team_p.id
                    LEFT JOIN usage_policies user_p ON u.policy_id = user_p.id
                    WHERE u.id = $1
                    """,
                    user_id,
                    timeout=0.15  # 150ms timeout (stability for 10K users)
                )

                if row:
                    return dict(row)

                # No policy found, return defaults
                return {
                    "daily_token_limit": 0,  # Unlimited
                    "monthly_token_limit": 0,
                    "over_limit_action": "BLOCK",
                    "fallback_model": None,
                    "agent_id": None,
                    "agent_name": None,
                    "agent_type": None,
                    "team_id": None,
                    "team_name": None,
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
                "user_id": UUID,
                "team_id": UUID,
                "agent_id": UUID,  # NEW: Agent this user belongs to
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
                        u.team_id,
                        u.agent_id,
                        u.policy_id as user_policy_id,
                        u.is_active
                    FROM users u
                    WHERE u.api_key_hash = $1
                      AND u.is_active = TRUE
                    """,
                    api_key_hash,
                    timeout=0.15  # 150ms timeout (stability for 10K users)
                )

                return dict(row) if row else None

        except asyncpg.exceptions.QueryCanceledError:
            logger.error(f"Query timeout for API key authentication")
            return None
        except Exception as e:
            logger.error(f"Error authenticating API key: {e}")
            return None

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
                        u.team_id,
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
            agent_id (UUID as string) if created successfully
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
                return str(agent_id)

        except Exception as e:
            logger.error(f"Error creating agent {agent_name}: {e}")
            return None

    async def update_agent_policy(self, agent_id: str, policy_id: int) -> bool:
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
    # Team Management (Team-based Token and Permission Control)
    # ========================================================================

    async def get_team_by_id(self, team_id: str) -> Optional[Dict[str, Any]]:
        """
        Get team information by ID.

        Returns:
            {
                "team_id": UUID,
                "team_name": str,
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
                        id as team_id,
                        team_name,
                        description,
                        policy_id,
                        allowed_models,
                        allowed_routes,
                        is_active
                    FROM teams
                    WHERE id = $1
                    """,
                    team_id,
                    timeout=0.15  # 150ms timeout (stability for 10K users)
                )
                return dict(row) if row else None

        except Exception as e:
            logger.error(f"Error fetching team {team_id}: {e}")
            return None

    async def get_all_teams(self) -> List[Dict[str, Any]]:
        """
        Fetch all teams for admin panel.

        Returns:
            List of team dicts with policy and member count
        """
        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch(
                    """
                    SELECT
                        t.id as team_id,
                        t.team_name,
                        t.description,
                        t.is_active,
                        t.allowed_models,
                        t.allowed_routes,
                        p.policy_name,
                        p.daily_token_limit,
                        p.monthly_token_limit,
                        p.over_limit_action,
                        p.fallback_model,
                        COUNT(DISTINCT u.id) as member_count
                    FROM teams t
                    LEFT JOIN usage_policies p ON t.policy_id = p.id
                    LEFT JOIN users u ON u.team_id = t.id
                    GROUP BY t.id, t.team_name, t.description, t.is_active, t.allowed_models, t.allowed_routes,
                             p.policy_name, p.daily_token_limit, p.monthly_token_limit, p.over_limit_action, p.fallback_model
                    ORDER BY t.team_name
                    """
                )
                return [dict(row) for row in rows]

        except Exception as e:
            logger.error(f"Error fetching all teams: {e}")
            return []

    async def create_team(
        self,
        team_name: str,
        description: str,
        policy_id: Optional[int] = None,
        allowed_models: Optional[List[str]] = None,
        allowed_routes: Optional[List[str]] = None
    ) -> Optional[str]:
        """
        Create a new team.

        Args:
            team_name: Unique team name
            description: Team description
            policy_id: ID of usage policy (optional)
            allowed_models: List of allowed model names (empty = all allowed)
            allowed_routes: List of allowed API routes (empty = all allowed)

        Returns:
            team_id (UUID as string) if created successfully
        """
        try:
            import json
            allowed_models_json = json.dumps(allowed_models or [])
            allowed_routes_json = json.dumps(allowed_routes or [])

            async with self.pool.acquire() as conn:
                team_id = await conn.fetchval(
                    """
                    INSERT INTO teams (team_name, description, policy_id, allowed_models, allowed_routes)
                    VALUES ($1, $2, $3, $4::jsonb, $5::jsonb)
                    RETURNING id
                    """,
                    team_name,
                    description,
                    policy_id,
                    allowed_models_json,
                    allowed_routes_json,
                    timeout=1.0
                )
                logger.info(f"Created team: {team_name} (id={team_id})")
                return str(team_id)

        except Exception as e:
            logger.error(f"Error creating team {team_name}: {e}")
            return None

    async def update_team(
        self,
        team_id: str,
        description: Optional[str] = None,
        policy_id: Optional[int] = None,
        allowed_models: Optional[List[str]] = None,
        allowed_routes: Optional[List[str]] = None
    ) -> bool:
        """
        Update team information.

        Args:
            team_id: Team UUID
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
                logger.warning(f"No updates provided for team {team_id}")
                return False

            updates.append(f"updated_at = CURRENT_TIMESTAMP")
            params.append(team_id)

            query = f"""
                UPDATE teams
                SET {', '.join(updates)}
                WHERE id = ${param_idx}
            """

            async with self.pool.acquire() as conn:
                result = await conn.execute(query, *params, timeout=1.0)

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.info(f"Updated team {team_id}")
                    return True
                else:
                    logger.warning(f"Team {team_id} not found")
                    return False

        except Exception as e:
            logger.error(f"Error updating team {team_id}: {e}")
            return False

    async def delete_team(self, team_id: str) -> bool:
        """
        Delete team.

        Note: This will set team_id to NULL for all users in the team.

        Args:
            team_id: Team UUID to delete

        Returns:
            True if deleted successfully
        """
        try:
            async with self.pool.acquire() as conn:
                # CRITICAL FIX: Wrap in transaction for atomicity
                # Without this, if DELETE fails, users are left teamless but team still exists
                async with conn.transaction():
                    # First, remove team_id from all users
                    await conn.execute(
                        """
                        UPDATE users
                        SET team_id = NULL
                        WHERE team_id = $1
                        """,
                        team_id,
                        timeout=1.0
                    )

                    # Then delete the team
                    result = await conn.execute(
                        """
                        DELETE FROM teams
                        WHERE id = $1
                        """,
                        team_id,
                        timeout=1.0
                    )

                    rows_affected = int(result.split()[-1]) if result else 0

                    if rows_affected > 0:
                        logger.info(f"Deleted team {team_id}")
                        return True
                    else:
                        logger.warning(f"Team {team_id} not found")
                        return False

        except Exception as e:
            logger.error(f"Error deleting team {team_id}: {e}")
            return False

    async def add_user_to_team(self, user_id: str, team_id: str, role: str = "user") -> bool:
        """
        Add user to a team with specified role.

        Args:
            user_id: User UUID
            team_id: Team UUID
            role: User role in the system ('user', 'team_admin', 'sys_admin')

        Returns:
            True if assigned successfully
        """
        try:
            async with self.pool.acquire() as conn:
                result = await conn.execute(
                    """
                    UPDATE users
                    SET team_id = $1,
                        role = $2,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $3
                    """,
                    team_id,
                    role,
                    user_id,
                    timeout=1.0
                )

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.info(f"Added user {user_id} to team {team_id} with role {role}")
                    return True
                else:
                    logger.warning(f"User {user_id} not found")
                    return False

        except Exception as e:
            logger.error(f"Error adding user {user_id} to team {team_id}: {e}")
            return False

    async def remove_user_from_team(self, user_id: str) -> bool:
        """
        Remove user from their current team.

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
                    SET team_id = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1
                    """,
                    user_id,
                    timeout=1.0
                )

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.info(f"Removed user {user_id} from team")
                    return True
                else:
                    logger.warning(f"User {user_id} not found")
                    return False

        except Exception as e:
            logger.error(f"Error removing user {user_id} from team: {e}")
            return False

    async def get_team_members(self, team_id: str) -> List[Dict[str, Any]]:
        """
        Get all members of a team.

        Args:
            team_id: Team UUID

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
                    WHERE u.team_id = $1
                    ORDER BY u.role DESC, u.username
                    """,
                    team_id,
                    timeout=1.0
                )
                return [dict(row) for row in rows]

        except Exception as e:
            logger.error(f"Error fetching team members for {team_id}: {e}")
            return []

    async def get_daily_team_usage(self, team_id: str, date_str: str) -> int:
        """
        Query today's accumulated token usage for a team from database.

        This is called during Cold Start (Redis key missing).

        Args:
            team_id: Team identifier
            date_str: Date string in YYYYMMDD format

        Returns:
            Total tokens used today by the team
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
                    WHERE team_id = $1
                      AND created_at >= $2
                      AND created_at < $3
                    """,
                    team_id,
                    start_of_day,
                    next_day,  # Fixed: now includes last second of day
                    timeout=0.1
                )

                logger.info(
                    f"Cold Start: Fetched daily usage for team={team_id}, "
                    f"date={date_str}, usage={result}"
                )

                return int(result) if result else 0

        except asyncpg.exceptions.QueryCanceledError:
            logger.error(f"Query timeout for team={team_id}, date={date_str}")
            return 0
        except Exception as e:
            logger.error(f"Error fetching daily team usage for team={team_id}: {e}")
            return 0

    async def check_team_model_access(self, team_id: str, model_name: str) -> bool:
        """
        Check if team has access to the specified model.

        Args:
            team_id: Team UUID
            model_name: Model name to check

        Returns:
            True if team can access the model, False otherwise
        """
        try:
            async with self.pool.acquire() as conn:
                allowed_models = await conn.fetchval(
                    """
                    SELECT allowed_models
                    FROM teams
                    WHERE id = $1
                    """,
                    team_id,
                    timeout=0.1
                )

                if not allowed_models:
                    # Empty list or NULL = all models allowed
                    return True

                # Check if model is in the allowed list
                return model_name in allowed_models

        except Exception as e:
            logger.error(f"Error checking model access for team {team_id}: {e}")
            # Fail-open: allow access on error
            return True

    async def check_team_route_access(self, team_id: str, route_path: str) -> bool:
        """
        Check if team has access to the specified API route.

        Args:
            team_id: Team UUID
            route_path: API route path to check (e.g., "/v1/chat/completions")

        Returns:
            True if team can access the route, False otherwise
        """
        try:
            async with self.pool.acquire() as conn:
                allowed_routes = await conn.fetchval(
                    """
                    SELECT allowed_routes
                    FROM teams
                    WHERE id = $1
                    """,
                    team_id,
                    timeout=0.1
                )

                if not allowed_routes:
                    # Empty list or NULL = all routes allowed
                    return True

                # Check if route is in the allowed list
                return route_path in allowed_routes

        except Exception as e:
            logger.error(f"Error checking route access for team {team_id}: {e}")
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
        team_name: Optional[str] = None,
        role: str = "user",
        username: Optional[str] = None
    ) -> bool:
        """
        Auto-provision user from SSO login.

        Creates or updates user with team assignment and role.
        If team doesn't exist, creates it with default policy.

        Args:
            user_id: User identifier (sub from SSO - unique ID)
            email: User email
            name: User display name
            team_name: Team name from SSO claims
            role: User role (user, team_admin, sys_admin)
            username: Username from SSO (preferred_username - human-readable)

        Returns:
            True if provisioned successfully
        """
        try:
            async with self.pool.acquire() as conn:
                # CRITICAL FIX: Wrap in transaction to prevent race conditions
                # Without this, concurrent SSO logins can create duplicate teams
                async with conn.transaction():
                    # Step 1: Find or create team
                    team_id = None
                    if team_name:
                        team_id = await conn.fetchval(
                            """
                            SELECT id FROM teams WHERE team_name = $1
                            """,
                            team_name,
                            timeout=1.0
                        )

                        if not team_id:
                            # Auto-create team with default policy
                            # ON CONFLICT DO NOTHING handles race condition
                            team_id = await conn.fetchval(
                                """
                                INSERT INTO teams (team_name, description)
                                VALUES ($1, $2)
                                ON CONFLICT (team_name) DO UPDATE
                                SET team_name = EXCLUDED.team_name
                                RETURNING id
                                """,
                                team_name,
                                f"Auto-created from SSO for {team_name}",
                                timeout=1.0
                            )
                            logger.info(f"Auto-created team: {team_name} (id={team_id})")

                    # Step 2: Check if user exists
                    existing_user = await conn.fetchval(
                        """
                        SELECT id FROM users WHERE id = $1
                        """,
                        user_id,
                        timeout=1.0
                    )

                    if existing_user:
                        # Update existing user (including username in case it changed)
                        await conn.execute(
                            """
                            UPDATE users
                            SET username = $1,
                                email = $2,
                                name = $3,
                                team_id = $4,
                                role = $5,
                                updated_at = CURRENT_TIMESTAMP
                            WHERE id = $6
                            """,
                            username or user_id,  # Use username if provided, fallback to user_id
                            email,
                            name,
                            team_id,
                            role,
                            user_id,
                            timeout=1.0
                        )
                        logger.info(f"Updated SSO user: {user_id} (username={username}) → team={team_name}, role={role}")
                    else:
                        # Create new user with temporary API key hash (will be replaced when user generates API key)
                        import hashlib
                        temp_api_key_hash = hashlib.sha256(f"sso-{user_id}-{email}".encode()).hexdigest()

                        await conn.execute(
                            """
                            INSERT INTO users (id, username, email, name, team_id, role, api_key_hash, is_active)
                            VALUES ($1, $2, $3, $4, $5, $6, $7, TRUE)
                            """,
                            user_id,
                            username or user_id,  # Use username if provided, fallback to user_id
                            email,
                            name,
                            team_id,
                            role,
                            temp_api_key_hash,
                            timeout=1.0
                        )
                        logger.info(f"Created SSO user: {user_id} (username={username}) → team={team_name}, role={role}")

                    return True

        except Exception as e:
            logger.error(f"Error auto-provisioning user {user_id}: {e}")
            return False

    async def get_or_create_team(self, team_name: str, description: str = "") -> Optional[str]:
        """
        Get existing team or create new one.

        Args:
            team_name: Team name
            description: Team description (used if creating new team)

        Returns:
            team_id (UUID as string) if successful
        """
        try:
            async with self.pool.acquire() as conn:
                # Try to find existing team
                team_id = await conn.fetchval(
                    """
                    SELECT id FROM teams WHERE team_name = $1
                    """,
                    team_name,
                    timeout=0.1
                )

                if team_id:
                    return str(team_id)

                # Create new team
                team_id = await conn.fetchval(
                    """
                    INSERT INTO teams (team_name, description)
                    VALUES ($1, $2)
                    RETURNING id
                    """,
                    team_name,
                    description or f"Auto-created for {team_name}",
                    timeout=1.0
                )

                logger.info(f"Created new team: {team_name} (id={team_id})")
                return str(team_id)

        except Exception as e:
            logger.error(f"Error getting/creating team {team_name}: {e}")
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
                    timeout=0.15  # 150ms timeout (stability for 10K users)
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
