"""
Model Transformation Helper Methods for custom_callback.py

이 코드를 custom_callback.py의 EnterpriseCustomLogger 클래스에 추가하세요.
"""

# ========================================================================
# Model Transformation Methods (Migration 004)
# ========================================================================

async def _get_period_key(self, period_type: str) -> str:
    """
    Generate Redis key suffix for model usage tracking.

    Args:
        period_type: 'daily', 'weekly', or 'monthly'

    Returns:
        Period key string (e.g., '20260414', '2026W15', '202604')
    """
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)

    if period_type == 'daily':
        # Format: YYYYMMDD
        return now.strftime('%Y%m%d')

    elif period_type == 'weekly':
        # Format: YYYYWNN (ISO week number, Monday-based)
        week_num = now.isocalendar()[1]
        return f"{now.year}W{week_num:02d}"

    elif period_type == 'monthly':
        # Format: YYYYMM
        return now.strftime('%Y%m')

    else:
        logger.warning(f"Invalid period_type: {period_type}, defaulting to daily")
        return now.strftime('%Y%m%d')


async def _get_model_usage(self, user_id: str, model: str, period_type: str, period_key: str) -> int:
    """
    Get current token usage for specific model from Redis Hash.

    Args:
        user_id: User identifier
        model: Model name (e.g., 'claude-3-5-sonnet')
        period_type: 'daily', 'weekly', or 'monthly'
        period_key: Redis key suffix (e.g., '20260414')

    Returns:
        Current token usage for the model

    Redis Key Format:
        model_tokens:{user_id}:{period_key} → HASH {model: tokens}
    """
    from redis_manager import redis_manager

    redis_key = f"model_tokens:{user_id}:{period_key}"

    try:
        # Get usage from Redis Hash
        usage_str = await redis_manager.redis.hget(redis_key, model)

        if usage_str is not None:
            return int(usage_str)
        else:
            # Model not found in hash, return 0
            return 0

    except Exception as e:
        logger.error(f"Error getting model usage from Redis: {e}")
        return 0  # Fail-open


async def _increment_model_usage(
    self,
    user_id: str,
    model: str,
    tokens: int,
    period_type: str,
    period_key: str
) -> int:
    """
    Increment model token usage in Redis Hash.

    Args:
        user_id: User identifier
        model: Model name
        tokens: Tokens to add
        period_type: 'daily', 'weekly', or 'monthly'
        period_key: Redis key suffix

    Returns:
        New total usage for the model
    """
    from redis_manager import redis_manager

    redis_key = f"model_tokens:{user_id}:{period_key}"

    try:
        # Increment usage in Hash
        new_usage = await redis_manager.redis.hincrby(redis_key, model, tokens)

        # Set expiration on first increment
        # TTL: daily=2 days, weekly=8 days, monthly=32 days
        ttl_map = {
            'daily': 2 * 24 * 3600,    # 2 days
            'weekly': 8 * 24 * 3600,   # 8 days
            'monthly': 32 * 24 * 3600  # 32 days
        }
        ttl = ttl_map.get(period_type, 2 * 24 * 3600)

        # Set TTL if this is the first key in the hash
        if new_usage == tokens:
            await redis_manager.redis.expire(redis_key, ttl)

        return new_usage

    except Exception as e:
        logger.error(f"Error incrementing model usage in Redis: {e}")
        return 0  # Fail-open


async def _get_available_model_from_chain(
    self,
    user_id: str,
    transformation_chain: list,
    model_token_limits: dict,
    period_type: str,
    period_key: str,
    requested_model: str
) -> Optional[str]:
    """
    Find the first available model in transformation chain that is under limit.

    Args:
        user_id: User identifier
        transformation_chain: Ordered list of models ["claude-3-5-sonnet", "gpt-4", "claude-3-haiku"]
        model_token_limits: Model limits {"claude-3-5-sonnet": 1000000, "gpt-4": 500000, "claude-3-haiku": null}
        period_type: 'daily', 'weekly', or 'monthly'
        period_key: Redis key suffix
        requested_model: Originally requested model

    Returns:
        Available model name, or None if all models exceeded
    """
    # If chain is empty, return requested model (no transformation)
    if not transformation_chain or len(transformation_chain) == 0:
        return requested_model

    # Try each model in chain
    for model in transformation_chain:
        # Get limit for this model
        limit = model_token_limits.get(model)

        # Check if unlimited (null or 0)
        if limit is None or limit == 0:
            logger.info(f"Model {model} is unlimited, using it")
            return model

        # Check current usage
        current_usage = await self._get_model_usage(user_id, model, period_type, period_key)

        if current_usage < limit:
            logger.info(
                f"Model {model} is under limit: {current_usage}/{limit} tokens, using it"
            )
            return model
        else:
            logger.debug(
                f"Model {model} exceeded limit: {current_usage}/{limit} tokens, trying next"
            )

    # All models in chain exceeded limits
    logger.warning(
        f"All models in transformation chain exceeded limits: chain={transformation_chain}"
    )
    return None


async def _apply_model_transformation(
    self,
    user_id: str,
    data: Dict[str, Any],
    policy: Dict[str, Any]
) -> bool:
    """
    Apply model transformation based on policy.

    Args:
        user_id: User identifier
        data: Request data (will be modified if transformation occurs)
        policy: User policy with model transformation settings

    Returns:
        True if transformation was applied, False otherwise
    """
    # Check if model transformation is enabled
    if not policy.get("enable_model_transformation", False):
        return False

    # Get transformation settings
    model_token_limits = policy.get("model_token_limits", {})
    transformation_chain = policy.get("transformation_chain", [])
    period_type = policy.get("model_limit_period", "daily")

    # If no limits or chain configured, skip transformation
    if not model_token_limits or not transformation_chain:
        return False

    # Get period key
    period_key = await self._get_period_key(period_type)

    # Get requested model
    requested_model = data.get("model", "")

    # Find available model in chain
    available_model = await self._get_available_model_from_chain(
        user_id,
        transformation_chain,
        model_token_limits,
        period_type,
        period_key,
        requested_model
    )

    # If no model available (all exceeded), return False to let other logic handle it
    if available_model is None:
        logger.warning(
            f"No available model in transformation chain for user={user_id}"
        )
        return False

    # If available model is different from requested, apply transformation
    if available_model != requested_model:
        logger.info(
            f"Model transformation: {requested_model} → {available_model} "
            f"(user={user_id}, period={period_type})"
        )

        # Modify request data
        data["model"] = available_model

        # Add transformation metadata
        if "metadata" not in data:
            data["metadata"] = {}

        data["metadata"]["_model_transformed"] = True
        data["metadata"]["_original_model"] = requested_model
        data["metadata"]["_transformed_model"] = available_model
        data["metadata"]["_transformation_period"] = period_type
        data["metadata"]["_transformation_period_key"] = period_key

        return True

    # No transformation needed (requested model is available)
    return False
