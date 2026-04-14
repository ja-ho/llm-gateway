"""
Hierarchical Group Methods to append to database.py

These methods should be added to the EnterpriseDatabaseManager class.
"""

HIERARCHICAL_METHODS = '''
    # ========================================================================
    # Hierarchical Group Methods (NEW)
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

        Application-level validation as required.

        Args:
            parent_group_id: Parent group UUID (None for root)

        Returns:
            Depth level of the new group (0-4)

        Raises:
            ValueError: If depth would exceed 4 (5 levels total)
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
                        f"Parent depth={parent_depth}, new depth={new_depth}"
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

        Validates depth before creating.

        Args:
            group_name: Group name (unique within parent)
            description: Group description
            parent_group_id: Parent group UUID (None for root)
            policy_id: ID of usage policy (optional)
            allowed_models: List of allowed model names (empty = all allowed)
            allowed_routes: List of allowed API routes (empty = all allowed)

        Returns:
            group_id (UUID as string) if created successfully

        Raises:
            ValueError: If depth would exceed maximum
        """
        try:
            # Validate depth (application-level check)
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
                return str(group_id)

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
'''
