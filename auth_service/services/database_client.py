"""
PostgreSQL Database Client for Auth Service
Direct database access for user and API key management
"""

import asyncpg
import hashlib
import secrets
import logging
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone

from auth_service.config import settings

logger = logging.getLogger(__name__)


class DatabaseClient:
    """
    Direct PostgreSQL client for auth-service user management.

    Replaces LiteLLM API calls with direct database operations.
    """

    def __init__(self):
        self.pool: Optional[asyncpg.Pool] = None

    async def initialize(self):
        """Initialize PostgreSQL connection pool."""
        try:
            self.pool = await asyncpg.create_pool(
                host=settings.postgres_host,
                port=settings.postgres_port,
                database=settings.postgres_db,
                user=settings.postgres_user,
                password=settings.postgres_password,
                min_size=5,
                max_size=20,
                command_timeout=5.0,
            )
            logger.info("Auth service PostgreSQL pool initialized")
        except Exception as e:
            logger.error(f"Failed to initialize PostgreSQL pool: {e}")
            raise

    async def close(self):
        """Close connection pool gracefully."""
        if self.pool:
            await self.pool.close()
            logger.info("PostgreSQL connection pool closed")

    # ========================================================================
    # User Management
    # ========================================================================

    async def auto_provision_user(
        self,
        user_id: str,
        email: str,
        name: str,
        group_name: Optional[str] = None,
        role: str = "user",
        username: Optional[str] = None
    ) -> Optional[int]:
        """
        Auto-provision user from SSO login.

        Creates or updates user with group assignment and role.
        If group doesn't exist, creates it with default policy.

        Args:
            user_id: User identifier (sub from SSO - for logging only)
            email: User email (unique identifier for database)
            name: User display name
            group_name: Group name from SSO claims
            role: User role (user, team_admin, sys_admin)
            username: Username from SSO (preferred_username - human-readable)

        Returns:
            User database ID (int BIGINT) if successful, None on error
        """
        try:
            async with self.pool.acquire() as conn:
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
                            group_id = await conn.fetchval(
                                """
                                INSERT INTO groups (group_name, description)
                                VALUES ($1, $2)
                                ON CONFLICT (group_name) DO UPDATE
                                SET group_name = EXCLUDED.group_name
                                RETURNING id
                                """,
                                group_name,
                                f"Auto-created from SSO: {group_name}",
                                timeout=2.0
                            )
                            logger.info(f"Auto-created group: {group_name} ({group_id})")

                    # Step 2: Check if user exists (by email)
                    db_user_id = await conn.fetchval(
                        """
                        SELECT id FROM users WHERE email = $1
                        """,
                        email,
                        timeout=1.0
                    )

                    if db_user_id:
                        # Update existing user
                        await conn.execute(
                            """
                            UPDATE users
                            SET
                                username = $1,
                                name = $2,
                                group_id = $3,
                                role = $4,
                                updated_at = CURRENT_TIMESTAMP
                            WHERE email = $5
                            """,
                            username or user_id,
                            name,
                            group_id,
                            role,
                            email,
                            timeout=2.0
                        )
                    else:
                        # Create new user (id auto-generated)
                        import hashlib
                        temp_api_key_hash = hashlib.sha256(f"sso-{user_id}-{email}".encode()).hexdigest()

                        db_user_id = await conn.fetchval(
                            """
                            INSERT INTO users (
                                username, email, name, group_id, role, api_key_hash,
                                is_active, created_at, updated_at
                            )
                            VALUES ($1, $2, $3, $4, $5, $6, TRUE, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                            RETURNING id
                            """,
                            username or user_id,
                            email,
                            name,
                            group_id,
                            role,
                            temp_api_key_hash,
                            timeout=2.0
                        )

                    logger.info(
                        f"Auto-provisioned user: sso_id={user_id}, db_id={db_user_id} "
                        f"(email={email}, group={group_name}, role={role})"
                    )
                    return db_user_id

        except Exception as e:
            logger.error(f"Error auto-provisioning user {user_id}: {e}")
            return None

    async def create_user(
        self,
        email: str,
        username: Optional[str] = None,
        name: Optional[str] = None,
        group_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        role: str = "user"
    ) -> Dict[str, Any]:
        """
        Create a new user with a generated API key.

        Args:
            email: User email address (unique identifier)
            username: Username (optional, defaults to email)
            name: Display name (optional)
            group_id: Group ID (optional, BIGINT)
            agent_id: Agent ID (optional, BIGINT)
            role: User role (user, team_admin, sys_admin)

        Returns:
            {
                "user_id": int,  # Auto-generated BIGINT
                "api_key": str,  # Plain text key (return only once!)
                "created_at": datetime
            }

        Raises:
            Exception: If user creation fails
        """
        try:
            # Generate API key
            api_key = f"sk-{secrets.token_urlsafe(32)}"
            api_key_hash = hashlib.sha256(api_key.encode()).hexdigest()

            async with self.pool.acquire() as conn:
                # Insert user (id auto-generated by BIGSERIAL)
                result = await conn.fetchrow(
                    """
                    INSERT INTO users (
                        username, email, name, group_id, agent_id,
                        role, api_key_hash, is_active, created_at, updated_at
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, TRUE, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                    RETURNING id, created_at
                    """,
                    username or email,
                    email,
                    name,
                    group_id,
                    agent_id,
                    role,
                    api_key_hash,
                    timeout=3.0
                )

                logger.info(f"User created: id={result['id']} (email={email}, role={role})")

                return {
                    "user_id": result["id"],  # Return integer ID
                    "api_key": api_key,  # Return plain text key once
                    "created_at": result["created_at"]
                }

        except asyncpg.UniqueViolationError as e:
            logger.error(f"User already exists: {user_id}")
            raise ValueError(f"User with ID {user_id} already exists")
        except Exception as e:
            logger.error(f"Error creating user {user_id}: {e}")
            raise

    async def get_user_policy(self, user_id: int) -> Optional[Dict[str, Any]]:
        """
        Get user info with group context for policy resolution.

        Args:
            user_id: User database ID (BIGINT)

        Returns:
            User dict with role, group_id, group_name, allowed_models
        """
        try:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow(
                    """
                    SELECT
                        u.id as user_id,
                        u.role,
                        u.group_id,
                        g.group_name,
                        g.allowed_models
                    FROM users u
                    LEFT JOIN groups g ON u.group_id = g.id
                    WHERE u.id = $1
                    """,
                    user_id,
                    timeout=1.0
                )

                if row:
                    return dict(row)

                # Return minimal defaults if user not found
                return {
                    "user_id": user_id,
                    "role": "user",
                    "group_id": None,
                    "group_name": None,
                    "allowed_models": None
                }

        except Exception as e:
            logger.error(f"Error fetching user policy for {user_id}: {e}")
            # Return defaults on error
            return {
                "user_id": user_id,
                "role": "user",
                "group_id": None,
                "group_name": None,
                "allowed_models": None
            }

    async def get_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        """
        Get user information by ID.

        Args:
            user_id: User UUID

        Returns:
            User dict with group/agent info, or None if not found
        """
        try:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow(
                    """
                    SELECT
                        u.id as user_id,
                        u.username,
                        u.email,
                        u.name,
                        u.group_id,
                        g.group_name,
                        u.agent_id,
                        a.agent_name,
                        u.role,
                        u.policy_id,
                        u.is_active,
                        u.created_at,
                        u.updated_at
                    FROM users u
                    LEFT JOIN groups g ON u.group_id = g.id
                    LEFT JOIN agents a ON u.agent_id = a.id
                    WHERE u.id = $1
                    """,
                    user_id,
                    timeout=1.0
                )

                return dict(row) if row else None

        except Exception as e:
            logger.error(f"Error fetching user {user_id}: {e}")
            return None

    async def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        """
        Get user information by email.

        Args:
            email: User email address

        Returns:
            User dict or None if not found
        """
        try:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow(
                    """
                    SELECT
                        u.id as user_id,
                        u.username,
                        u.email,
                        u.name,
                        u.group_id,
                        u.agent_id,
                        u.role,
                        u.is_active
                    FROM users u
                    WHERE u.email = $1
                    """,
                    email,
                    timeout=1.0
                )

                return dict(row) if row else None

        except Exception as e:
            logger.error(f"Error fetching user by email {email}: {e}")
            return None

    async def update_user(
        self,
        user_id: str,
        username: Optional[str] = None,
        email: Optional[str] = None,
        name: Optional[str] = None,
        group_id: Optional[str] = None,
        role: Optional[str] = None,
        is_active: Optional[bool] = None
    ) -> bool:
        """
        Update user information.

        Args:
            user_id: User UUID
            username: New username (optional)
            email: New email (optional)
            name: New name (optional)
            group_id: New group ID (optional)
            role: New role (optional)
            is_active: Active status (optional)

        Returns:
            True if updated successfully
        """
        try:
            # Build dynamic UPDATE query
            updates = []
            params = []
            param_idx = 1

            if username is not None:
                updates.append(f"username = ${param_idx}")
                params.append(username)
                param_idx += 1

            if email is not None:
                updates.append(f"email = ${param_idx}")
                params.append(email)
                param_idx += 1

            if name is not None:
                updates.append(f"name = ${param_idx}")
                params.append(name)
                param_idx += 1

            if group_id is not None:
                updates.append(f"group_id = ${param_idx}")
                params.append(group_id)
                param_idx += 1

            if role is not None:
                updates.append(f"role = ${param_idx}")
                params.append(role)
                param_idx += 1

            if is_active is not None:
                updates.append(f"is_active = ${param_idx}")
                params.append(is_active)
                param_idx += 1

            if not updates:
                logger.warning(f"No updates provided for user {user_id}")
                return False

            updates.append(f"updated_at = CURRENT_TIMESTAMP")
            params.append(user_id)

            query = f"""
                UPDATE users
                SET {', '.join(updates)}
                WHERE id = ${param_idx}
            """

            async with self.pool.acquire() as conn:
                result = await conn.execute(query, *params, timeout=2.0)

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected > 0:
                    logger.info(f"Updated user {user_id}")
                    return True
                else:
                    logger.warning(f"User {user_id} not found")
                    return False

        except Exception as e:
            logger.error(f"Error updating user {user_id}: {e}")
            return False

    async def list_users(self, limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
        """
        List all users with pagination.

        Args:
            limit: Maximum number of users to return
            offset: Number of users to skip

        Returns:
            List of user dicts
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
                        u.group_id,
                        g.group_name,
                        u.role,
                        u.is_active,
                        u.created_at
                    FROM users u
                    LEFT JOIN groups g ON u.group_id = g.id
                    ORDER BY u.created_at DESC
                    LIMIT $1 OFFSET $2
                    """,
                    limit,
                    offset,
                    timeout=2.0
                )

                return [dict(row) for row in rows]

        except Exception as e:
            logger.error(f"Error listing users: {e}")
            return []

    # ========================================================================
    # API Key Management
    # ========================================================================

    async def generate_key(
        self,
        user_id: str,
        key_alias: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Generate a new API key for user (replaces existing key).

        Note: Current schema supports ONE key per user.
        This method regenerates the user's API key.

        Args:
            user_id: User UUID
            key_alias: Friendly name for the key (not stored, for compatibility)

        Returns:
            {
                "user_id": str,
                "key": str,  # Plain text key (return only once!)
                "key_alias": str,
                "created_at": datetime
            }

        Raises:
            ValueError: If user not found
        """
        try:
            # Generate new API key
            api_key = f"sk-{secrets.token_urlsafe(32)}"
            api_key_hash = hashlib.sha256(api_key.encode()).hexdigest()

            async with self.pool.acquire() as conn:
                # Update user's API key
                result = await conn.fetchrow(
                    """
                    UPDATE users
                    SET api_key_hash = $1,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $2
                    RETURNING id, updated_at
                    """,
                    api_key_hash,
                    user_id,
                    timeout=2.0
                )

                if not result:
                    raise ValueError(f"User {user_id} not found")

                logger.info(f"API key regenerated for user {user_id}")

                return {
                    "user_id": user_id,
                    "key": api_key,  # Return plain text key once
                    "key_alias": key_alias or f"key-{user_id[:8]}",
                    "created_at": result["updated_at"]
                }

        except ValueError:
            raise
        except Exception as e:
            logger.error(f"Error generating key for user {user_id}: {e}")
            raise

    async def list_keys(self, user_id: str) -> List[Dict[str, Any]]:
        """
        List API keys for user.

        Note: Current schema supports ONE key per user.
        Returns a single-item list for compatibility with LiteLLM API.

        Args:
            user_id: User UUID

        Returns:
            List with single key info (masked)
        """
        try:
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow(
                    """
                    SELECT
                        u.id as user_id,
                        u.api_key_hash,
                        u.updated_at as key_created_at,
                        u.is_active
                    FROM users u
                    WHERE u.id = $1
                    """,
                    user_id,
                    timeout=1.0
                )

                if not row:
                    return []

                # Return masked key info
                return [{
                    "user_id": user_id,
                    "key_hash": row["api_key_hash"],
                    "key_alias": f"key-{user_id[:8]}",
                    "key_preview": f"sk-...{row['api_key_hash'][:8]}",
                    "created_at": row["key_created_at"],
                    "is_active": row["is_active"]
                }]

        except Exception as e:
            logger.error(f"Error listing keys for user {user_id}: {e}")
            return []

    async def delete_key(self, user_id: str) -> Dict[str, Any]:
        """
        Delete user's API key (deactivate user).

        Note: Current schema has ONE key per user.
        This method deactivates the user instead of deleting the key.

        Args:
            user_id: User UUID

        Returns:
            {"status": "deleted", "user_id": str}

        Raises:
            ValueError: If user not found
        """
        try:
            async with self.pool.acquire() as conn:
                result = await conn.execute(
                    """
                    UPDATE users
                    SET is_active = FALSE,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $1
                    """,
                    user_id,
                    timeout=2.0
                )

                rows_affected = int(result.split()[-1]) if result else 0

                if rows_affected == 0:
                    raise ValueError(f"User {user_id} not found")

                logger.info(f"User deactivated (key deleted): {user_id}")

                return {
                    "status": "deleted",
                    "user_id": user_id
                }

        except ValueError:
            raise
        except Exception as e:
            logger.error(f"Error deleting key for user {user_id}: {e}")
            raise

    # ========================================================================
    # Usage Statistics (for compatibility)
    # ========================================================================

    async def get_daily_usage(self, user_id: str) -> List[Dict[str, Any]]:
        """
        Get daily usage statistics for user.

        Args:
            user_id: User UUID

        Returns:
            List of daily usage records from token_usage_logs
        """
        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch(
                    """
                    SELECT
                        DATE(created_at) as usage_date,
                        SUM(total_tokens) as total_tokens,
                        SUM(prompt_tokens) as prompt_tokens,
                        SUM(completion_tokens) as completion_tokens,
                        COUNT(*) as request_count
                    FROM token_usage_logs
                    WHERE user_id = $1
                    GROUP BY DATE(created_at)
                    ORDER BY usage_date DESC
                    LIMIT 30
                    """,
                    user_id,
                    timeout=2.0
                )

                return [dict(row) for row in rows]

        except Exception as e:
            logger.error(f"Error fetching daily usage for user {user_id}: {e}")
            return []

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


# Global singleton instance
db_client = DatabaseClient()
