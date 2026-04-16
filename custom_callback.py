"""
Enterprise LiteLLM Custom Logger - Enhanced with RPM Throttling

Combines V2 architecture with CodeMate's RPM Throttling feature:
- Hierarchical Policy (Global → Group → User)
- Cold Start + Distributed Lock + Staggered Expiration
- BLOCK/FALLBACK modes
- **RPM Throttling** (CodeMate feature): When limit exceeded, throttle to N requests/minute instead of hard block

Architecture:
- Sync Path (<  10ms): Redis-only auth & rate limiting
- Async Path (< 1ms): Stdout JSON logging (Vector → Kafka → ClickHouse/PostgreSQL)
"""

import hashlib
import json
import logging
import sys
import asyncio
import os
import jwt
import uuid
from typing import Any, Dict, Literal, Optional
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException, Request
from litellm.integrations.custom_logger import CustomLogger

# Import managers
from redis_manager import redis_manager
from database import db_manager

# Import JWT authenticator
from litellm_jwt_auth import get_jwt_authenticator

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def _json_default(obj):
    """Handle UUID and other non-serializable types for json.dumps."""
    if isinstance(obj, uuid.UUID):
        return str(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


# Environment variables for RPM feature
ENABLE_RPM_THROTTLING = os.getenv("ENABLE_RPM_THROTTLING", "true").lower() == "true"
DEFAULT_RPM_LIMIT = int(os.getenv("DEFAULT_RPM_LIMIT", "12"))


class EnterpriseTokenLoggerEnhanced(CustomLogger):
    """
    Ultra-high performance logger with RPM Throttling option.

    Rate Limiting Modes:
    1. BLOCK: Hard 429 rejection (default for V2)
    2. FALLBACK: Switch to cheaper model (V2 feature)
    3. **RPM_THROTTLE**: Allow N requests per minute (CodeMate feature)

    Key Principles:
    1. Sync operations: Redis ONLY (no PostgreSQL blocking)
    2. Cold Start: PostgreSQL query only when Redis key missing (with distributed lock)
    3. Async operations: Stdout JSON emit (Vector will collect)
    4. No heavy I/O: No OTEL, no Kafka producer, no direct DB insert
    """

    def __init__(self):
        super().__init__()
        self.initialized = False

        # Performance tuning (optimized for 10K users)
        self.redis_timeout = 0.2  # 200ms timeout for Redis operations (stability for high load)
        self.db_timeout = 0.15    # 150ms timeout for PostgreSQL (Cold Start only)
        self.cold_start_lock_ttl = 5  # 5 seconds lock for Cold Start initialization

        # RPM throttling config
        self.enable_rpm_throttling = ENABLE_RPM_THROTTLING
        self.default_rpm_limit = DEFAULT_RPM_LIMIT

    # ========================================================================
    # SYNC PATH: Authentication & Rate Limiting (< 10ms target)
    # ========================================================================

    async def async_pre_call_hook(
        self,
        user_api_key_dict: Dict[str, Any],
        cache: Any,
        data: Dict[str, Any],
        call_type: Literal["completion", "embeddings", "image_generation", "moderation", "audio_transcription"],
    ) -> Optional[Dict[str, Any]]:
        """
        Synchronous control plane: Auth + Rate Limit + RPM Throttling.

        Flow:
        1. Extract Virtual API Key → Authenticate via Redis
        2. Check daily usage in Redis
        3. If key missing (Cold Start) → Query PostgreSQL with distributed lock
        4. Check policy mode:
           - BLOCK: Return 429
           - FALLBACK: Switch model
           - RPM_THROTTLE: Check requests per minute

        Performance: < 10ms (Redis only), < 50ms (Cold Start with PostgreSQL)
        """
        try:
            # Lazy initialization
            if not self.initialized:
                await self._initialize()

            # Extract Virtual API Key from request
            api_key = getattr(user_api_key_dict, "api_key", "") or ""
            logger.info(f"[DEBUG] api_key type={type(api_key).__name__}, value={api_key[:20]}..., starts_with_sk={api_key.startswith('sk-')}")
            logger.info(f"[DEBUG] user_api_key_dict attrs={[a for a in dir(user_api_key_dict) if not a.startswith('_')]}")
            if not api_key:
                logger.warning("Missing API key in request")
                raise HTTPException(status_code=401, detail="Missing API key")

            # All requests must go through Redis-based auth (JWT or API Key)
            # No master key bypass — custom_callback is the sole auth layer

            # Step 1: Authenticate - Get user info (JWT or API Key)
            auth_result = await self._authenticate_user(api_key)
            if not auth_result:
                logger.warning(f"Authentication failed for key: {api_key[:16]}...")
                raise HTTPException(status_code=401, detail="Invalid API key")

            user_id = auth_result.get("user_id")
            auth_method = auth_result.get("auth_method", "unknown")

            # Store user_id in metadata for later use
            if "metadata" not in data:
                data["metadata"] = {}
            data["metadata"]["_user_id"] = user_id
            data["metadata"]["_auth_method"] = auth_method
            data["metadata"]["_api_key_hash"] = self._hash_key(api_key)
            data["metadata"]["_request_timestamp"] = datetime.now(timezone.utc).isoformat()

            # Extract client information from headers (for analytics)
            # Note: These are typically provided by LiteLLM proxy or should be injected
            # by the calling service. We extract from litellm_params if available.
            litellm_params = data.get("litellm_params", {})
            proxy_server_request = litellm_params.get("proxy_server_request")

            # Extract client-provided session ID from headers (for coding agents)
            client_session_id = None
            if proxy_server_request:
                # Extract from FastAPI Request object
                headers = getattr(proxy_server_request, "headers", {})
                data["metadata"]["_user_agent"] = headers.get("user-agent", "unknown")

                # IP extraction with Load Balancer support (X-Forwarded-For, X-Real-IP)
                # Priority: X-Forwarded-For > X-Real-IP > Direct client IP
                x_forwarded_for = headers.get("x-forwarded-for", "")
                if x_forwarded_for:
                    # X-Forwarded-For can be comma-separated, take first (original client)
                    ip_address = x_forwarded_for.split(",")[0].strip()
                else:
                    ip_address = headers.get("x-real-ip", "")
                    if not ip_address and hasattr(proxy_server_request, "client"):
                        ip_address = getattr(proxy_server_request.client, "host", "unknown")
                    elif not ip_address:
                        ip_address = "unknown"

                data["metadata"]["_ip_address"] = ip_address

                # Extract client session ID (for 3-ID architecture: context-aware agents)
                # Priority: X-Session-Id > X-Thread-Id
                client_session_id = headers.get("x-session-id") or headers.get("x-thread-id")
            else:
                # Fallback defaults
                data["metadata"]["_user_agent"] = "unknown"
                data["metadata"]["_ip_address"] = "unknown"

            # Generate or retrieve session ID with client validation
            client_fingerprint = self._extract_client_fingerprint(data)
            session_id = await self._get_or_create_session(
                user_id,
                client_fingerprint,
                client_session_id=client_session_id
            )
            data["metadata"]["_session_id"] = session_id

            # Step 2: Rate Limiting - Check daily usage
            today = datetime.now(timezone.utc).strftime("%Y%m%d")
            current_usage = await self._get_daily_usage(user_id, today)

            # Get policy based on auth method
            if auth_method == "jwt":
                # JWT: group_id, role already in payload (SSO에서 처리함)
                # DB 조회 없이 Redis에서 team policy만 조회
                group_id = auth_result.get("group_id")
                group_name = auth_result.get("group_name")
                role = auth_result.get("role", "user")
                allowed_models = auth_result.get("allowed_models", [])

                # Group policy 조회 (Redis cached)
                if group_id:
                    policy = await self._get_group_policy(group_id)
                else:
                    policy = {"daily_limit": 0, "mode": "BLOCK"}

                # JWT에 allowed_models가 있으면 우선 사용
                if allowed_models:
                    policy["allowed_models"] = allowed_models

                logger.debug(f"JWT auth: user={user_id}, group={group_name}, role={role}")

            else:
                # API Key: 기존 방식 (DB lookup)
                policy = await self._get_user_policy(user_id)
                group_id = policy.get("group_id")
                group_name = policy.get("group_name")
                role = policy.get("role", "user")

            # Apply time-based policy (P2 Feature)
            agent_id = policy.get("agent_id")
            policy = await self._get_time_based_policy(policy, group_id=group_id, agent_id=agent_id)

            daily_limit = policy.get("daily_limit", 0)
            mode = policy.get("mode", "BLOCK")  # BLOCK, FALLBACK, or RPM_THROTTLE
            fallback_model = policy.get("fallback_model", "")
            rpm_limit = policy.get("rpm_limit", self.default_rpm_limit)

            # Store agent info in metadata (for UC 1.2/1.5 logging and analytics)
            agent_id = policy.get("agent_id")
            agent_name = policy.get("agent_name")
            agent_type = policy.get("agent_type")

            if agent_id:
                data["metadata"]["_agent_id"] = str(agent_id)
                data["metadata"]["_agent_name"] = agent_name
                data["metadata"]["_agent_type"] = agent_type

            # Store team info in metadata (for team-based analytics)
            if group_id:
                data["metadata"]["_group_id"] = str(group_id)
                data["metadata"]["_group_name"] = group_name
                data["metadata"]["_role"] = role

            # Migration 006: Budget Features
            # 1. Prepare response headers dict for budget warnings
            response_headers = {}

            # 2. Add budget warning headers (if approaching limit)
            await self._add_budget_warning_headers(user_id, policy, response_headers)

            # 3. Apply budget-based transformation (if configured)
            budget_over_action = policy.get("budget_over_action", "INHERIT_COST")
            if budget_over_action == "AUTO_TRANSFORM":
                await self._apply_budget_transformation(user_id, data, policy)

            # 4. Store response headers in metadata for later injection
            if response_headers:
                data["metadata"]["_budget_headers"] = response_headers

            # Step 3: Group-based Permission Checks
            allowed_models = policy.get("allowed_models", [])
            allowed_routes = policy.get("allowed_routes", [])

            # Check model permission
            requested_model = data.get("model", "")
            if allowed_models and len(allowed_models) > 0:
                if requested_model not in allowed_models:
                    logger.warning(
                        f"Model access denied: group={group_name}, model={requested_model}, "
                        f"allowed={allowed_models}"
                    )
                    raise HTTPException(
                        status_code=403,
                        detail=f"Group '{group_name}' does not have access to model '{requested_model}'. Allowed models: {', '.join(allowed_models)}"
                    )

            # Check route permission (if route info available)
            # Note: Route checking requires request path which may not be available in all contexts
            # This is a placeholder for future implementation if route info is added to data dict

            # Step 3.5: Model Transformation (Migration 004)
            # Apply model transformation before checking overall token limits
            # This allows automatic switching to alternative models when per-model limits are exceeded
            transformation_applied = await self._apply_model_transformation(user_id, data, policy)
            if transformation_applied:
                # Model was transformed, metadata already updated in _apply_model_transformation
                logger.info(
                    f"Model transformation applied: {data['metadata'].get('_original_model')} → "
                    f"{data['metadata'].get('_transformed_model')}"
                )

            # Step 3.6: Cost Limit Check (Migration 005)
            # Check BOTH daily and monthly cost limits
            # Only check cost for paid models (skip free models for performance)
            model = data.get("model", "")
            is_free_model = self._is_free_model(model)

            if not is_free_model:  # Only check cost for paid models
                use_daily_cost = policy.get("use_daily_cost_limit", False)
                use_monthly_cost = policy.get("use_monthly_cost_limit", False)

                if use_daily_cost or use_monthly_cost:
                    today = datetime.now(timezone.utc).strftime("%Y%m%d")
                    month = today[:6]  # "202604"

                    # Check daily cost limit
                    if use_daily_cost:
                        current_daily_cost = await self._get_daily_cost_usage(user_id, today)
                        data["metadata"]["_daily_cost_before"] = float(current_daily_cost)
                        data["metadata"]["_daily_cost_limit"] = float(policy.get("daily_cost_limit", 0.0))

                        await self._check_cost_limit(user_id, current_daily_cost, policy, data, "daily")

                    # Check monthly cost limit
                    if use_monthly_cost:
                        current_monthly_cost = await self._get_monthly_cost_usage(user_id, month)
                        data["metadata"]["_monthly_cost_before"] = float(current_monthly_cost)
                        data["metadata"]["_monthly_cost_limit"] = float(policy.get("monthly_cost_limit", 0.0))

                        await self._check_cost_limit(user_id, current_monthly_cost, policy, data, "monthly")

            # Step 3.7: PEAK State Check (Migration 005)
            # If user is in PEAK state, apply stricter RPM limit
            # This prevents overload during peak hours by throttling heavy users
            if policy.get("enable_peak_detection", False):
                peak_state, peak_reason = await redis_manager.get_peak_state(user_id)

                if peak_state == "PEAK":
                    # User is in PEAK state, apply peak_rpm_limit
                    peak_rpm_limit = policy.get("peak_rpm_limit", 25)
                    current_minute = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
                    peak_rpm_key = f"rpm:peak:{user_id}:{current_minute}"

                    # Increment PEAK RPM counter
                    peak_rpm_count = await redis_manager.redis.incr(peak_rpm_key)
                    if peak_rpm_count == 1:
                        await redis_manager.redis.expire(peak_rpm_key, 60)

                    # Check if exceeded PEAK RPM limit
                    if peak_rpm_count > peak_rpm_limit:
                        raise HTTPException(
                            status_code=429,
                            detail=(
                                f"You are currently in PEAK state due to high system load. "
                                f"Limited to {peak_rpm_limit} requests per minute. "
                                f"Reason: {peak_reason.get('reason', 'system_overload')}"
                            )
                        )

                    # Add PEAK metadata for logging
                    data["metadata"]["_peak_state"] = "PEAK"
                    data["metadata"]["_peak_rpm_count"] = peak_rpm_count
                    data["metadata"]["_peak_rpm_limit"] = peak_rpm_limit
                    data["metadata"]["_peak_reason"] = peak_reason

                    logger.debug(
                        f"PEAK RPM check: user={user_id}, requests={peak_rpm_count}/{peak_rpm_limit}, "
                        f"reason={peak_reason.get('reason', 'unknown')}"
                    )
                else:
                    # User in NORMAL state
                    data["metadata"]["_peak_state"] = "NORMAL"

            # Step 4: Token Limit Check (existing)
            # Check if limit exceeded
            if daily_limit > 0 and current_usage >= daily_limit:
                logger.warning(
                    f"Daily limit exceeded: user={user_id}, "
                    f"usage={current_usage}, limit={daily_limit}, mode={mode}"
                )

                # Handle based on mode
                if mode == "BLOCK":
                    # Hard block (429)
                    raise HTTPException(
                        status_code=429,
                        detail=f"Daily token limit exceeded. Used: {current_usage:,}, Limit: {daily_limit:,}. Resets at midnight UTC."
                    )

                elif mode == "FALLBACK" and fallback_model:
                    # Switch to fallback model
                    original_model = data.get("model", "")
                    data["model"] = fallback_model
                    logger.info(
                        f"Switching to fallback model: {original_model} → {fallback_model} "
                        f"(user={user_id}, usage={current_usage}/{daily_limit})"
                    )
                    data["metadata"]["_fallback_applied"] = True
                    data["metadata"]["_original_model"] = original_model

                elif mode == "RPM_THROTTLE" or self.enable_rpm_throttling:
                    # RPM Throttling: Allow N requests per minute
                    current_minute = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
                    rpm_key = f"rpm:{user_id}:{current_minute}"

                    # Increment RPM counter
                    rpm_count = await redis_manager.redis.incr(rpm_key)
                    if rpm_count == 1:
                        # Set expiration on first increment
                        await redis_manager.redis.expire(rpm_key, 60)

                    # Check if exceeded RPM limit
                    if rpm_count > rpm_limit:
                        raise HTTPException(
                            status_code=429,
                            detail=(
                                f"Daily token limit ({daily_limit:,}) exceeded. "
                                f"Currently limited to {rpm_limit} requests per minute. "
                                f"Resets at midnight UTC."
                            )
                        )

                    logger.info(
                        f"RPM throttling: user={user_id}, requests={rpm_count}/{rpm_limit} this minute"
                    )
                    data["metadata"]["_rpm_throttled"] = True
                    data["metadata"]["_rpm_count"] = rpm_count
                    data["metadata"]["_rpm_limit"] = rpm_limit

                else:
                    # Unknown mode or no fallback model: default to BLOCK
                    raise HTTPException(
                        status_code=429,
                        detail=f"Daily token limit exceeded. Used: {current_usage:,}, Limit: {daily_limit:,}"
                    )

            # Store current usage and policy for logging and PEAK evaluation
            data["metadata"]["_usage_before"] = current_usage
            data["metadata"]["_daily_limit"] = daily_limit
            data["metadata"]["_policy_mode"] = mode
            data["metadata"]["_policy"] = policy  # For PEAK evaluation in post_call

            logger.debug(f"Request authorized: user={user_id}, usage={current_usage}/{daily_limit}, mode={mode}")
            return data

        except HTTPException:
            raise  # Re-raise HTTP exceptions (401, 429)
        except Exception as e:
            logger.error(f"Error in async_pre_call_hook: {e}", exc_info=True)
            # Fail-open: Allow request on unexpected errors (avoid total outage)
            logger.warning("Failing open due to unexpected error")
            return data

    async def async_post_call_success_hook(
        self,
        data: Dict[str, Any],
        user_api_key_dict: Dict[str, Any],
        response: Any,
    ):
        """No-op: required by newer LiteLLM CustomLogger interface."""
        pass

    # ========================================================================
    # ASYNC PATH: Token Deduction + Stdout Logging (< 1ms target)
    # ========================================================================

    async def async_log_success_event(
        self,
        kwargs: Dict[str, Any],
        response_obj: Any,
        start_time: float,
        end_time: float
    ):
        """
        Asynchronous data plane: Token deduction + Log emission.

        Flow:
        1. Extract token usage from response
        2. INCRBY Redis counter (sync, critical)
        3. Emit JSON log to stdout (async, fire-and-forget)

        Performance: < 1ms (Redis INCRBY + stdout write)
        """
        try:
            # Extract metadata (LiteLLM may pass it at top-level or inside litellm_params)
            metadata = kwargs.get("metadata", {})
            if not metadata.get("_user_id"):
                litellm_params = kwargs.get("litellm_params", {})
                metadata = litellm_params.get("metadata", metadata)
            user_id = metadata.get("_user_id")

            if not user_id:
                logger.warning("Missing user_id in success event metadata")
                return

            # Extract client telemetry headers (for ROI analytics: LOC per dollar)
            litellm_params = kwargs.get("litellm_params", {})
            proxy_server_request = litellm_params.get("proxy_server_request")

            if proxy_server_request:
                headers = getattr(proxy_server_request, "headers", {})

                # Extract Lines of Code (LOC) telemetry
                loc_added = int(headers.get("x-agent-telemetry-loc-added", 0))
                loc_deleted = int(headers.get("x-agent-telemetry-loc-deleted", 0))

                if loc_added > 0 or loc_deleted > 0:
                    metadata["_loc_added"] = loc_added
                    metadata["_loc_deleted"] = loc_deleted
                    logger.debug(f"Telemetry captured: LOC added={loc_added}, deleted={loc_deleted}")

            # Extract token usage from response
            total_tokens = 0
            prompt_tokens = 0
            completion_tokens = 0

            if hasattr(response_obj, "usage"):
                total_tokens = getattr(response_obj.usage, "total_tokens", 0)
                prompt_tokens = getattr(response_obj.usage, "prompt_tokens", 0)
                completion_tokens = getattr(response_obj.usage, "completion_tokens", 0)

            if total_tokens <= 0:
                logger.debug("No tokens to log (streaming or error)")
                return

            # Step 1: Deduct tokens from Redis daily counter
            today = datetime.now(timezone.utc).strftime("%Y%m%d")
            await redis_manager.increment_usage("daily", user_id, total_tokens)

            # Step 1.5: Increment per-model usage tracking (Migration 004)
            # Track usage for model transformation feature
            model_transformed = metadata.get("_model_transformed", False)
            transformation_period = metadata.get("_transformation_period")
            transformation_period_key = metadata.get("_transformation_period_key")

            # Determine which model to track (transformed or original)
            model_to_track = kwargs.get("model", "")

            # Only track if transformation is enabled (indicated by presence of transformation metadata)
            if transformation_period and transformation_period_key and model_to_track:
                try:
                    new_model_usage = await self._increment_model_usage(
                        user_id,
                        model_to_track,
                        total_tokens,
                        transformation_period,
                        transformation_period_key
                    )
                    logger.debug(
                        f"Model usage tracked: user={user_id}, model={model_to_track}, "
                        f"tokens={total_tokens}, new_usage={new_model_usage}, "
                        f"period={transformation_period}"
                    )
                except Exception as e:
                    logger.error(f"Error tracking model usage: {e}")
                    # Fail-open: Don't block on tracking errors

            # Step 1.6: Calculate and track cost (Migration 005)
            model = kwargs.get("model", "")

            # Calculate cost
            try:
                cost_usd = await self._calculate_request_cost(
                    model=model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    response_obj=response_obj
                )
            except Exception as e:
                # Fail-closed for paid models, fail-open for free models
                if self._is_free_model(model):
                    logger.warning(f"Cost calculation failed for free model {model}: {e}")
                    cost_usd = 0.0
                else:
                    logger.error(f"Cost calculation CRITICAL failure for paid model {model}: {e}")
                    raise  # Block request (fail-closed for paid models)

            # Track cost in Redis (skip if free model)
            if cost_usd > 0.0:
                today = datetime.now(timezone.utc).strftime("%Y%m%d")
                await redis_manager.increment_cost(user_id, cost_usd, today)

                logger.debug(
                    f"Cost tracked: user={user_id}, model={model}, "
                    f"cost=${cost_usd:.6f}, tokens={total_tokens}"
                )

            # Add cost to metadata for logging
            metadata["_request_cost_usd"] = float(cost_usd)
            metadata["_cost_per_1k_tokens"] = float(cost_usd / total_tokens * 1000) if total_tokens > 0 else 0.0

            # Step 1.7: TTFT (Time To First Token) measurement (Migration 005)
            # TTFT is used as system load indicator for PEAK state detection
            ttft_seconds = None
            try:
                # For streaming responses, LiteLLM captures first token time
                if hasattr(response_obj, "created"):
                    # Calculate TTFT: first token time - request start time
                    created_timestamp = float(response_obj.created)
                    request_start_timestamp = start_time.timestamp() if isinstance(start_time, datetime) else float(start_time)
                    ttft_seconds = created_timestamp - request_start_timestamp

                    # Sanity check: TTFT should be positive and reasonable (< 60s)
                    if ttft_seconds > 0 and ttft_seconds < 60:
                        # Store TTFT in Redis sorted set for percentile calculation
                        import uuid
                        request_id = str(uuid.uuid4())
                        minute_key = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")

                        await redis_manager.add_ttft_measurement(
                            ttft_seconds=ttft_seconds,
                            request_id=request_id,
                            minute_key=minute_key
                        )

                        metadata["_ttft_seconds"] = float(ttft_seconds)
                        logger.debug(f"TTFT measured: {ttft_seconds:.3f}s for user={user_id}, model={model}")
                    else:
                        logger.warning(f"Invalid TTFT: {ttft_seconds}s (expected 0-60s)")
                        ttft_seconds = None

            except Exception as e:
                logger.warning(f"TTFT measurement failed: {e}")
                # Fail-open: TTFT is for optimization, not critical

            # Step 2: Emit JSON log to stdout (Vector will collect)
            await self._emit_usage_log(
                user_id=user_id,
                model=kwargs.get("model", ""),
                tokens={
                    "prompt": prompt_tokens,
                    "completion": completion_tokens,
                    "total": total_tokens,
                },
                latency_ms=int((end_time - start_time).total_seconds() * 1000),
                metadata=metadata,
            )

            # Step 3: Emit API request audit event (for analytics)
            await self._emit_api_request_audit(
                user_id=user_id,
                kwargs=kwargs,
                response_obj=response_obj,
                start_time=start_time,
                end_time=end_time,
                metadata=metadata,
            )

            # Step 4: Emit raw request event (messages + completion → ClickHouse)
            await self._emit_raw_request_event(
                user_id=user_id,
                model=kwargs.get("model", ""),
                tokens={
                    "prompt": prompt_tokens,
                    "completion": completion_tokens,
                    "total": total_tokens,
                },
                latency_ms=int((end_time - start_time).total_seconds() * 1000),
                kwargs=kwargs,
                response_obj=response_obj,
                metadata=metadata,
            )

            # Step 5: Emit code modification event if LOC data available
            loc_added = metadata.get("_loc_added", 0)
            loc_deleted = metadata.get("_loc_deleted", 0)
            if loc_added > 0 or loc_deleted > 0:
                await self._emit_code_modification_event(
                    user_id=user_id,
                    session_id=metadata.get("_session_id", "unknown"),
                    action="code_edited",
                    lines_added=loc_added,
                    lines_removed=loc_deleted,
                    metadata={
                        "model": kwargs.get("model", ""),
                        "tokens_used": total_tokens,
                        "agent_name": metadata.get("_agent_name"),
                    }
                )

            # Step 5: PEAK state evaluation (Migration 005)
            # Evaluate if user should enter/exit PEAK state based on TTFT percentile
            # This runs asynchronously and doesn't block the response
            if ttft_seconds is not None:
                policy = metadata.get("_policy", {})
                if policy.get("enable_peak_detection", False):
                    try:
                        await self._evaluate_peak_state(
                            user_id=user_id,
                            policy=policy,
                            total_tokens=total_tokens,
                            today=today
                        )
                    except Exception as e:
                        logger.warning(f"PEAK evaluation failed for user={user_id}: {e}")
                        # Fail-open: PEAK evaluation is optimization, not critical

            # Step 6: Budget overage event logging (Migration 006)
            # Log budget overage events when user crosses warning thresholds
            budget_pct = metadata.get("_budget_percentage")
            if budget_pct is not None and budget_pct >= 80:
                # User has crossed budget warning threshold
                try:
                    budget_event = {
                        "event_type": "budget_overage",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "user_id": user_id,
                        "group_id": metadata.get("_group_id"),
                        "group_name": metadata.get("_group_name"),
                        "budget_percentage": float(budget_pct),
                        "severity": "critical" if budget_pct >= 90 else "warning",
                        "action_taken": (
                            "transform" if metadata.get("_budget_transformed")
                            else "fallback" if metadata.get("_cost_fallback_applied")
                            else "throttle" if metadata.get("_cost_rpm_throttled")
                            else "none"
                        ),
                        "model": kwargs.get("model", ""),
                        "transformed_model": data.get("model") if metadata.get("_budget_transformed") else None,
                        "estimated_cost": estimated_cost,
                        "metadata": {
                            "daily_spent": metadata.get("_daily_cost_current"),
                            "daily_limit": metadata.get("_daily_cost_limit"),
                            "monthly_spent": metadata.get("_monthly_cost_current"),
                            "monthly_limit": metadata.get("_monthly_cost_limit"),
                        }
                    }

                    # Emit to stdout for Vector → Kafka → ClickHouse pipeline
                    print(json.dumps(budget_event), flush=True)

                    logger.info(
                        f"Budget overage event: user={user_id}, percentage={budget_pct:.1f}%, "
                        f"severity={'critical' if budget_pct >= 90 else 'warning'}, "
                        f"action={budget_event['action_taken']}"
                    )

                except Exception as e:
                    logger.error(f"Error emitting budget overage event for user={user_id}: {e}")
                    # Fail-open: don't block on event logging errors

            logger.debug(
                f"Usage logged: user={user_id}, tokens={total_tokens}, "
                f"latency={(end_time - start_time).total_seconds()*1000:.1f}ms"
            )

        except Exception as e:
            logger.error(f"Error in async_log_success_event: {e}", exc_info=True)
            # Fail-open: Don't block successful responses due to logging errors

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

    # ========================================================================
    # Cost Calculation and Tracking Methods (Migration 005)
    # ========================================================================

    def _is_free_model(self, model: str) -> bool:
        """
        Check if model is free (cost=0.0).

        Free models skip cost tracking for performance optimization.

        Args:
            model: Model name (e.g., "llama3.1-8b")

        Returns:
            True if model is free, False if paid
        """
        FREE_MODELS = {
            "llama3.1-8b",
            "llama3.1-70b",
            "mistral-7b",
        }
        return model in FREE_MODELS

    def _get_model_cost_from_config(self, model: str) -> tuple[float, float]:
        """
        Get model cost from config as fallback when LiteLLM fails.

        Args:
            model: Model name

        Returns:
            (input_cost_per_token, output_cost_per_token) in USD
            (0.0, 0.0) if model not found or free
        """
        # Model pricing (sync with config.yaml and Migration 005 SQL)
        MODEL_COSTS = {
            # Anthropic Claude
            "claude-3-5-sonnet-20241022": (3.0e-06, 1.5e-05),
            "claude-3-5-haiku-20241022": (8.0e-07, 4.0e-06),
            "claude-3-haiku-20240307": (2.5e-07, 1.25e-06),
            "claude-3-opus-20240229": (1.5e-05, 7.5e-05),
            "claude-3-sonnet-20240229": (3.0e-06, 1.5e-05),
            # Free models
            "llama3.1-8b": (0.0, 0.0),
            "llama3.1-70b": (0.0, 0.0),
            "mistral-7b": (0.0, 0.0),
        }

        return MODEL_COSTS.get(model, (0.0, 0.0))

    async def _calculate_request_cost(
        self,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        response_obj: Any = None
    ) -> float:
        """
        Calculate cost of LLM request in USD.

        Strategy:
        1. Try LiteLLM's completion_cost() (most accurate)
        2. Fallback to manual calculation from config
        3. Error handling:
           - Free models: Fail-open (return 0.0)
           - Paid models: Fail-closed (raise exception)

        Args:
            model: Model name
            prompt_tokens: Input token count
            completion_tokens: Output token count
            response_obj: LiteLLM response object (optional)

        Returns:
            Cost in USD (float)

        Raises:
            Exception: For paid models if cost calculation fails (fail-closed)
        """
        try:
            # Strategy 1: LiteLLM completion_cost (preferred)
            if response_obj is not None:
                try:
                    import litellm
                    cost = litellm.completion_cost(
                        completion_response=response_obj,
                        model=model
                    )
                    if cost is not None and cost >= 0:
                        logger.debug(f"Cost from LiteLLM: ${cost:.6f} (model={model})")
                        return float(cost)
                except Exception as e:
                    logger.warning(f"LiteLLM completion_cost failed for {model}: {e}")

            # Strategy 2: Manual calculation from config
            input_cost_per_token, output_cost_per_token = self._get_model_cost_from_config(model)

            if input_cost_per_token == 0.0 and output_cost_per_token == 0.0:
                # Free model
                logger.debug(f"Free model detected: {model} (cost=0.0)")
                return 0.0

            cost = (prompt_tokens * input_cost_per_token) + (completion_tokens * output_cost_per_token)
            logger.debug(
                f"Cost from config: ${cost:.6f} (model={model}, "
                f"prompt={prompt_tokens}*{input_cost_per_token:.8f}, "
                f"completion={completion_tokens}*{output_cost_per_token:.8f})"
            )
            return cost

        except Exception as e:
            # Fail-closed for paid models, fail-open for free models
            if self._is_free_model(model):
                logger.warning(f"Cost calculation failed for free model {model}: {e}")
                return 0.0
            else:
                logger.error(
                    f"CRITICAL: Cost calculation failed for paid model {model}: {e}",
                    exc_info=True
                )
                raise  # Fail-closed: Block request for paid models

    async def _get_daily_cost_usage(self, user_id: str, date_str: str) -> float:
        """
        Get daily cost usage with Cold Start handling.

        Returns: current cost in USD (float)
        """
        cost_key = f"cost:daily:{user_id}:{date_str}"

        # Try Redis first
        cost = await redis_manager.get_daily_cost(user_id, date_str)
        if cost > 0:
            return cost

        # Cold Start: Initialize from 0.0 (start tracking from now)
        logger.debug(f"Cost Cold Start: Initializing cost key for {user_id} on {date_str}")

        # Distributed lock (same pattern as token Cold Start)
        lock_key = f"lock:{cost_key}"
        lock_value = str(uuid.uuid4())
        lock_acquired = await redis_manager.redis.set(
            lock_key, lock_value, nx=True, ex=self.cold_start_lock_ttl
        )

        if not lock_acquired:
            # Wait for initialization
            for attempt in range(6):
                await asyncio.sleep(0.05)
                cost = await redis_manager.get_daily_cost(user_id, date_str)
                if cost >= 0:  # Key exists (even if 0.0)
                    logger.debug(f"Cost Cold Start wait success after {(attempt+1)*50}ms")
                    return cost

            logger.warning(f"Cost Cold Start timeout for {cost_key}")
            return 0.0

        try:
            # Initialize cost key with 0.0
            await redis_manager.initialize_cost_key_with_expiration(
                user_id, 0.0, date_str
            )
            return 0.0

        finally:
            # Release lock
            lua_script = """
            if redis.call("get", KEYS[1]) == ARGV[1] then
                return redis.call("del", KEYS[1])
            else
                return 0
            end
            """
            try:
                await redis_manager.redis.eval(lua_script, 1, lock_key, lock_value)
            except Exception as e:
                logger.error(f"Error releasing cost lock {lock_key}: {e}")

    async def _get_monthly_cost_usage(self, user_id: str, month_str: str) -> float:
        """
        Get monthly cost usage from Redis.

        Returns: current cost in USD (float)
        """
        return await redis_manager.get_monthly_cost(user_id, month_str)

    # ========================================================================
    # Budget Warning & Transformation Methods (Migration 006)
    # ========================================================================

    async def _add_budget_warning_headers(
        self,
        user_id: str,
        policy: Dict[str, Any],
        response_headers: Dict[str, str]
    ) -> None:
        """
        Add X-Budget-Warning headers if user is approaching budget limit.

        Adds headers when budget usage >= threshold_1 (default 80%):
        - X-Budget-Warning: <percentage>
        - X-Budget-Status: "warning" or "critical"
        - X-Budget-Daily-Spent: <amount>
        - X-Budget-Daily-Limit: <limit>
        - X-Budget-Monthly-Spent: <amount>
        - X-Budget-Monthly-Limit: <limit>

        Args:
            user_id: User identifier
            policy: User's usage policy
            response_headers: Dict to populate with headers (modified in-place)
        """
        try:
            # Get global thresholds from Redis (cached)
            threshold_1_str = await redis_manager.redis.get("global:budget_threshold_1")
            threshold_2_str = await redis_manager.redis.get("global:budget_threshold_2")

            threshold_1 = int(threshold_1_str) if threshold_1_str else 80
            threshold_2 = int(threshold_2_str) if threshold_2_str else 90

            # Calculate budget percentages
            daily_pct = await redis_manager.get_budget_percentage(user_id, policy, "daily")
            monthly_pct = await redis_manager.get_budget_percentage(user_id, policy, "monthly")

            # Find maximum percentage (most critical)
            max_pct = max(daily_pct or 0, monthly_pct or 0)

            # Only add headers if >= threshold_1
            if max_pct >= threshold_1:
                response_headers["X-Budget-Warning"] = str(int(max_pct))
                response_headers["X-Budget-Status"] = "critical" if max_pct >= threshold_2 else "warning"

                # Add detailed cost information
                if daily_pct is not None:
                    daily_cost = await redis_manager.get_daily_cost(user_id)
                    daily_limit = policy.get("daily_cost_limit", 0.0)
                    response_headers["X-Budget-Daily-Spent"] = f"${daily_cost:.2f}"
                    response_headers["X-Budget-Daily-Limit"] = f"${daily_limit:.2f}"
                    response_headers["X-Budget-Daily-Percentage"] = f"{daily_pct:.1f}%"

                if monthly_pct is not None:
                    monthly_cost = await redis_manager.get_monthly_cost(user_id)
                    monthly_limit = policy.get("monthly_cost_limit", 0.0)
                    response_headers["X-Budget-Monthly-Spent"] = f"${monthly_cost:.2f}"
                    response_headers["X-Budget-Monthly-Limit"] = f"${monthly_limit:.2f}"
                    response_headers["X-Budget-Monthly-Percentage"] = f"{monthly_pct:.1f}%"

                logger.info(
                    f"Budget warning: user={user_id}, percentage={max_pct:.1f}%, "
                    f"status={'critical' if max_pct >= threshold_2 else 'warning'}"
                )

        except Exception as e:
            logger.error(f"Error adding budget warning headers for user {user_id}: {e}")
            # Fail gracefully - don't block request due to header generation error

    async def _apply_budget_transformation(
        self,
        user_id: str,
        data: Dict[str, Any],
        policy: Dict[str, Any]
    ) -> bool:
        """
        Apply budget-aware model transformation.

        Checks transformation_chain for budget_threshold_pct and transforms
        to cheaper model if budget usage exceeds threshold.

        Args:
            user_id: User identifier
            data: Request data (modified in-place if transformation applied)
            policy: User's usage policy

        Returns:
            True if transformation was applied, False otherwise

        Example transformation_chain:
            [
                {"model": "claude-opus-4", "budget_threshold_pct": 50},
                {"model": "claude-3-5-sonnet-20241022", "budget_threshold_pct": 80},
                {"model": "claude-3-5-haiku-20241022", "budget_threshold_pct": 95},
                {"model": "llama3.1-70b"}  # No threshold = always available
            ]

            At 60% budget: claude-opus-4 blocked, routes to sonnet
            At 85% budget: sonnet blocked, routes to haiku
            At 98% budget: haiku blocked, routes to llama (free)
        """
        try:
            # Check if policy uses budget-based transformation
            if policy.get("budget_over_action") != "AUTO_TRANSFORM":
                return False

            transformation_chain = policy.get("transformation_chain", [])
            if not transformation_chain:
                return False

            # Get current budget percentage (max of daily/monthly)
            daily_pct = await redis_manager.get_budget_percentage(user_id, policy, "daily")
            monthly_pct = await redis_manager.get_budget_percentage(user_id, policy, "monthly")
            budget_pct = max(daily_pct or 0, monthly_pct or 0)

            # Store original model
            original_model = data.get("model")

            # Find first available model based on budget threshold
            for item in transformation_chain:
                if isinstance(item, str):
                    # Simple format: ["model1", "model2"]
                    target_model = item
                    threshold = None
                else:
                    # Object format: {"model": "...", "budget_threshold_pct": 50}
                    target_model = item.get("model")
                    threshold = item.get("budget_threshold_pct")

                # Check if this model is available at current budget level
                # Model is available if: threshold is None OR budget < threshold
                if threshold is None or budget_pct < threshold:
                    # Transform to this model
                    data["model"] = target_model
                    data["metadata"]["_budget_transformed"] = True
                    data["metadata"]["_original_model"] = original_model
                    data["metadata"]["_budget_percentage"] = budget_pct
                    data["metadata"]["_budget_threshold"] = threshold

                    logger.info(
                        f"Budget transformation: user={user_id}, {original_model} → {target_model}, "
                        f"budget={budget_pct:.1f}%, threshold={threshold or 'none'}"
                    )

                    return True

            # No available model found (all blocked by budget)
            logger.warning(
                f"Budget transformation failed: user={user_id}, budget={budget_pct:.1f}%, "
                f"no available models in chain"
            )
            return False

        except Exception as e:
            logger.error(f"Error in budget transformation for user {user_id}: {e}")
            return False

    async def _check_cost_limit(
        self,
        user_id: str,
        current_cost: float,
        policy: Dict[str, Any],
        data: Dict[str, Any],
        limit_type: str  # "daily" or "monthly"
    ) -> bool:
        """
        Check if user has exceeded cost limit and apply action.

        Args:
            user_id: User identifier
            current_cost: Current cost usage in USD
            policy: User policy dict
            data: Request data (will be modified if fallback applied)
            limit_type: "daily" or "monthly"

        Returns:
            True if limit exceeded and action taken
            False if under limit or no cost limit configured

        Raises:
            HTTPException: If limit exceeded and action is BLOCK
        """
        if limit_type == "daily":
            use_limit = policy.get("use_daily_cost_limit", False)
            cost_limit = policy.get("daily_cost_limit", 0.0)
        else:  # monthly
            use_limit = policy.get("use_monthly_cost_limit", False)
            cost_limit = policy.get("monthly_cost_limit", 0.0)

        if not use_limit or not cost_limit or cost_limit <= 0:
            # No cost limit configured
            return False

        if current_cost < cost_limit:
            # Under limit
            return False

        # Cost limit exceeded
        cost_over_limit_action = policy.get("cost_over_limit_action", "INHERIT_TOKEN")

        logger.warning(
            f"{limit_type.capitalize()} cost limit exceeded: user={user_id}, "
            f"cost=${current_cost:.4f}, limit=${cost_limit:.4f}, "
            f"action={cost_over_limit_action}"
        )

        # Determine action
        if cost_over_limit_action == "INHERIT_TOKEN":
            # Use same action as token limit
            cost_over_limit_action = policy.get("over_limit_action", "BLOCK")

        if cost_over_limit_action == "BLOCK":
            raise HTTPException(
                status_code=429,
                detail=f"{limit_type.capitalize()} cost limit exceeded. Spent: ${current_cost:.2f}, Limit: ${cost_limit:.2f}. Resets at {'midnight' if limit_type == 'daily' else 'month start'} UTC."
            )

        elif cost_over_limit_action == "FALLBACK_FREE":
            # Switch to free model
            FREE_MODELS = ["llama3.1-8b", "llama3.1-70b", "mistral-7b"]
            original_model = data.get("model", "")

            # Use first available free model
            fallback_model = FREE_MODELS[0]  # Default to llama3.1-8b

            logger.info(
                f"Cost limit fallback: {original_model} → {fallback_model} "
                f"(user={user_id}, {limit_type} cost=${current_cost:.2f}/${cost_limit:.2f})"
            )

            data["model"] = fallback_model
            data["metadata"]["_cost_fallback_applied"] = True
            data["metadata"]["_original_model_cost"] = original_model
            data["metadata"][f"_{limit_type}_cost_current"] = float(current_cost)
            data["metadata"][f"_{limit_type}_cost_limit"] = float(cost_limit)

            return True

        elif cost_over_limit_action == "RPM_THROTTLE":
            # RPM throttling
            current_minute = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
            rpm_key = f"rpm:cost:{user_id}:{current_minute}"
            rpm_limit = policy.get("rpm_limit", self.default_rpm_limit)

            rpm_count = await redis_manager.redis.incr(rpm_key)
            if rpm_count == 1:
                await redis_manager.redis.expire(rpm_key, 60)

            if rpm_count > rpm_limit:
                raise HTTPException(
                    status_code=429,
                    detail=(
                        f"{limit_type.capitalize()} cost limit (${cost_limit:.2f}) exceeded. "
                        f"Currently limited to {rpm_limit} requests per minute. "
                        f"Resets at {'midnight' if limit_type == 'daily' else 'month start'} UTC."
                    )
                )

            logger.info(f"Cost RPM throttling: user={user_id}, requests={rpm_count}/{rpm_limit}")
            data["metadata"]["_cost_rpm_throttled"] = True
            data["metadata"]["_cost_rpm_count"] = rpm_count

            return True

        elif cost_over_limit_action == "BLOCK_WITH_SUGGESTION":
            # Block with suggested free models (Migration 006)
            FREE_MODELS_DISPLAY = "llama3.1-8b, llama3.1-70b, mistral-7b"
            raise HTTPException(
                status_code=429,
                detail=(
                    f"{limit_type.capitalize()} cost limit exceeded.\n"
                    f"Spent: ${current_cost:.2f}, Limit: ${cost_limit:.2f}\n\n"
                    f"Suggested free models: {FREE_MODELS_DISPLAY}\n"
                    f"Resets at {'midnight' if limit_type == 'daily' else 'month start'} UTC."
                )
            )

        elif cost_over_limit_action == "AUTO_TRANSFORM":
            # Budget-aware model transformation (Migration 006)
            transformed = await self._apply_budget_transformation(user_id, data, policy)

            if not transformed:
                # Transformation failed (no available models), block request
                raise HTTPException(
                    status_code=429,
                    detail=(
                        f"{limit_type.capitalize()} cost limit exceeded. "
                        f"Spent: ${current_cost:.2f}, Limit: ${cost_limit:.2f}. "
                        f"No available models in transformation chain."
                    )
                )

            # Transformation succeeded
            logger.info(
                f"Cost limit auto-transform: user={user_id}, {limit_type} "
                f"cost=${current_cost:.2f}/${cost_limit:.2f}, "
                f"model={data.get('model')}"
            )

            data["metadata"]["_cost_transform_applied"] = True
            data["metadata"][f"_{limit_type}_cost_current"] = float(current_cost)
            data["metadata"][f"_{limit_type}_cost_limit"] = float(cost_limit)

            return True

        # Unknown action, default to BLOCK
        raise HTTPException(
            status_code=429,
            detail=f"{limit_type.capitalize()} cost limit exceeded. Spent: ${current_cost:.2f}, Limit: ${cost_limit:.2f}"
        )

    # ========================================================================
    # PEAK State Evaluation (Migration 005)
    # ========================================================================

    async def _evaluate_peak_state(
        self,
        user_id: str,
        policy: Dict[str, Any],
        total_tokens: int,
        today: str
    ):
        """
        Evaluate if user should enter/exit PEAK state based on 4-AND condition.

        4-AND Condition for PEAK Entry:
        1. Time Window: Current time is within peak_time_start and peak_time_end
        2. Token Cap: User has consumed > daily_token_cap tokens today
        3. TTFT Threshold: p75 TTFT > ttft_enter_sec (system overload detected)
        4. Minimum Samples: At least min_ttft_samples measurements in current minute

        PEAK Exit (Hysteresis):
        - Exit when p75 TTFT < ttft_exit_sec (system recovered)
        - Or after 3 consecutive minutes with low samples (< min_ttft_samples)

        Args:
            user_id: User identifier
            policy: User policy with PEAK configuration
            total_tokens: Tokens used in this request
            today: Date string (YYYYMMDD)
        """
        try:
            # Evaluation guard: Don't evaluate more than once per minute per user
            # This prevents evaluation spam and reduces Redis load
            can_evaluate = await redis_manager.check_evaluation_guard(user_id, guard_seconds=60)
            if not can_evaluate:
                logger.debug(f"PEAK evaluation skipped (guard active): user={user_id}")
                return

            # Extract PEAK policy parameters
            peak_time_start = policy.get("peak_time_start", "00:00")  # HH:MM
            peak_time_end = policy.get("peak_time_end", "00:00")
            ttft_percentile = policy.get("ttft_percentile", 75)
            ttft_enter_sec = policy.get("ttft_enter_sec", 5.0)
            ttft_exit_sec = policy.get("ttft_exit_sec", 2.0)
            daily_token_cap = policy.get("daily_token_cap")
            min_ttft_samples = policy.get("min_ttft_samples", 10)

            # Get current PEAK state
            current_state, current_reason = await redis_manager.get_peak_state(user_id)
            is_currently_peak = (current_state == "PEAK")

            # Condition 1: Time Window Check
            # Check if current time (KST) is within peak hours
            from datetime import datetime, timezone, timedelta
            kst = timezone(timedelta(hours=9))
            now_kst = datetime.now(kst)
            current_time_str = now_kst.strftime("%H:%M")

            # Parse peak_time_start and peak_time_end
            start_hour, start_min = map(int, peak_time_start.split(":"))
            end_hour, end_min = map(int, peak_time_end.split(":"))

            # Convert to minutes since midnight for comparison
            current_minutes = now_kst.hour * 60 + now_kst.minute
            start_minutes = start_hour * 60 + start_min
            end_minutes = end_hour * 60 + end_min

            # Handle case where time window is disabled (00:00 to 00:00)
            if start_minutes == 0 and end_minutes == 0:
                in_time_window = True  # Always evaluate (no time restriction)
            elif start_minutes <= end_minutes:
                # Normal case: 09:00 to 18:00
                in_time_window = start_minutes <= current_minutes <= end_minutes
            else:
                # Wrap-around case: 22:00 to 02:00 (next day)
                in_time_window = current_minutes >= start_minutes or current_minutes <= end_minutes

            if not in_time_window:
                logger.debug(
                    f"PEAK evaluation skipped (outside time window): user={user_id}, "
                    f"time={current_time_str}, window={peak_time_start}-{peak_time_end}"
                )
                return

            # Condition 2: Token Cap Check
            # Only users who have consumed significant tokens are PEAK candidates
            if daily_token_cap is not None and daily_token_cap > 0:
                current_daily_tokens = await redis_manager.get_daily_usage(user_id, today)
                if current_daily_tokens < daily_token_cap:
                    logger.debug(
                        f"PEAK evaluation skipped (below token cap): user={user_id}, "
                        f"tokens={current_daily_tokens}/{daily_token_cap}"
                    )
                    return

            # Condition 3 & 4: TTFT Threshold and Minimum Samples
            # Get current TTFT percentile from Redis sorted set
            minute_key = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
            ttft_value, sample_count = await redis_manager.get_ttft_percentile(
                percentile=ttft_percentile,
                minute_key=minute_key
            )

            # Condition 4: Check minimum samples
            if sample_count < min_ttft_samples:
                # Not enough samples for reliable percentile
                if is_currently_peak:
                    # User is in PEAK state, check for exit via low sample streak
                    streak = await redis_manager.increment_low_sample_streak(user_id)
                    if streak >= 3:
                        # Exit PEAK after 3 consecutive minutes with low samples
                        await redis_manager.set_peak_state(
                            user_id=user_id,
                            state="NORMAL",
                            reason={
                                "reason": "low_sample_streak",
                                "streak": streak,
                                "samples": sample_count,
                                "min_required": min_ttft_samples
                            },
                            ttl=86400  # 24 hours
                        )
                        logger.info(
                            f"PEAK → NORMAL: user={user_id}, reason=low_sample_streak, "
                            f"streak={streak}, samples={sample_count}"
                        )
                    else:
                        logger.debug(
                            f"PEAK state maintained (low samples): user={user_id}, "
                            f"streak={streak}/3, samples={sample_count}"
                        )
                else:
                    logger.debug(
                        f"PEAK evaluation skipped (insufficient samples): user={user_id}, "
                        f"samples={sample_count}/{min_ttft_samples}"
                    )
                return

            # Reset low sample streak (we have enough samples now)
            if is_currently_peak:
                await redis_manager.reset_low_sample_streak(user_id)

            # Condition 3: TTFT Threshold Check (with hysteresis)
            if is_currently_peak:
                # User in PEAK state → Check exit threshold (hysteresis)
                if ttft_value < ttft_exit_sec:
                    # System recovered, exit PEAK state
                    await redis_manager.set_peak_state(
                        user_id=user_id,
                        state="NORMAL",
                        reason={
                            "reason": "ttft_below_exit_threshold",
                            "ttft_p75": ttft_value,
                            "exit_threshold": ttft_exit_sec,
                            "samples": sample_count
                        },
                        ttl=86400
                    )
                    logger.info(
                        f"PEAK → NORMAL: user={user_id}, TTFT p{ttft_percentile}={ttft_value:.3f}s "
                        f"< exit_threshold={ttft_exit_sec}s, samples={sample_count}"
                    )
                else:
                    logger.debug(
                        f"PEAK state maintained: user={user_id}, TTFT p{ttft_percentile}={ttft_value:.3f}s, "
                        f"exit_threshold={ttft_exit_sec}s"
                    )
            else:
                # User in NORMAL state → Check entry threshold
                if ttft_value > ttft_enter_sec:
                    # System overload detected, enter PEAK state
                    peak_users_count = await redis_manager.get_peak_users_count()

                    await redis_manager.set_peak_state(
                        user_id=user_id,
                        state="PEAK",
                        reason={
                            "reason": "ttft_above_enter_threshold",
                            "ttft_p75": ttft_value,
                            "enter_threshold": ttft_enter_sec,
                            "samples": sample_count,
                            "peak_users_count": peak_users_count + 1
                        },
                        ttl=86400
                    )
                    logger.warning(
                        f"NORMAL → PEAK: user={user_id}, TTFT p{ttft_percentile}={ttft_value:.3f}s "
                        f"> enter_threshold={ttft_enter_sec}s, samples={sample_count}, "
                        f"total_peak_users={peak_users_count + 1}"
                    )
                else:
                    logger.debug(
                        f"NORMAL state maintained: user={user_id}, TTFT p{ttft_percentile}={ttft_value:.3f}s, "
                        f"enter_threshold={ttft_enter_sec}s"
                    )

        except Exception as e:
            logger.error(f"PEAK evaluation error for user={user_id}: {e}", exc_info=True)
            # Fail-open: Don't crash on evaluation errors

    # ========================================================================
    # Helper Methods
    # ========================================================================

    async def _initialize(self):
        """Lazy initialization of connections"""
        logger.info("Initializing EnterpriseTokenLoggerEnhanced...")
        await redis_manager.initialize()
        await db_manager.initialize()
        self.initialized = True
        logger.info("EnterpriseTokenLoggerEnhanced initialized successfully")

    def _hash_key(self, api_key: str) -> str:
        """Hash API key for caching (SHA256)"""
        return hashlib.sha256(api_key.encode()).hexdigest()

    async def _authenticate_user(self, token: str) -> Optional[Dict[str, Any]]:
        """
        Authenticate user via JWT or API Key.

        Supports two authentication methods:
        1. JWT Token (stateless, returns full payload with group_id, role)
        2. API Key (stateful, returns only user_id)

        Token format detection:
        - If starts with "sk-": API Key
        - Otherwise: JWT Token

        Returns:
            - JWT: dict with user_id, group_id, role, etc.
            - API Key: dict with only user_id (for backward compatibility)
        """
        # Detect authentication method
        # LiteLLM may pass the original key ("sk-...") or a pre-hashed value
        if token.startswith("sk-"):
            # Raw API Key - needs hashing
            user_id = await self._authenticate_api_key(token, pre_hashed=False)
            return {"user_id": user_id, "auth_method": "api_key"} if user_id else None
        elif token.startswith("eyJ"):
            # JWT token (base64-encoded JSON starts with "eyJ")
            jwt_payload = await self._authenticate_jwt(token)
            if jwt_payload:
                jwt_payload["auth_method"] = "jwt"
            return jwt_payload
        else:
            # Pre-hashed API key from LiteLLM
            user_id = await self._authenticate_api_key(token, pre_hashed=True)
            return {"user_id": user_id, "auth_method": "api_key"} if user_id else None

    async def _authenticate_api_key(self, api_key: str, pre_hashed: bool = False) -> Optional[str]:
        """
        Authenticate user via API Key (stateful).

        Flow:
        1. Check Redis cache
        2. If miss, query PostgreSQL
        3. Cache result for 5 minutes

        Returns: user_id or None
        """
        api_key_hash = api_key if pre_hashed else self._hash_key(api_key)
        cache_key = f"auth:api_key:{api_key_hash}"

        # Try Redis cache first
        user_id = await redis_manager.redis.get(cache_key)
        if user_id:
            logger.debug(f"API Key auth cache hit: {user_id}")
            return user_id.decode() if isinstance(user_id, bytes) else user_id

        # Cold Start: Query PostgreSQL
        logger.debug(f"API Key auth cache miss, querying PostgreSQL: {api_key[:16]}...")

        try:
            user_data = await db_manager.get_user_by_api_key(api_key_hash)

            if user_data:
                # Extract user_id from returned dict
                user_id = str(user_data.get("user_id"))
                is_active = user_data.get("is_active", True)

                # Double-check is_active (defense in depth)
                if not is_active:
                    logger.warning(
                        f"Inactive user attempted access: {user_id}. "
                        f"API key: {api_key[:16]}..."
                    )
                    return None

                # Cache for 5 minutes
                await redis_manager.redis.setex(cache_key, 300, user_id)
                logger.info(f"User authenticated via API Key: {user_id} (active)")
                return user_id
            else:
                logger.warning(f"API key not found or user inactive: {api_key[:16]}...")
                return None

        except Exception as e:
            logger.error(f"Database authentication error: {e}")
            return None

    async def _authenticate_jwt(self, token: str) -> Optional[Dict[str, Any]]:
        """
        Authenticate user via JWT token (stateless).

        Flow:
        1. Verify JWT signature with JWKS (local cache)
        2. Extract user_id, group_id, role from payload
        3. No database lookup required (SSO already provisioned)

        Returns: dict with user_id, group_id, group_name, role, allowed_models
        """
        try:
            jwt_auth = get_jwt_authenticator()
            payload = jwt_auth.verify_token(token)

            user_id = payload.get("user_id")
            if not user_id:
                logger.warning("JWT payload missing user_id (sub)")
                return None

            logger.info(f"User authenticated via JWT: {user_id}, group={payload.get('group_name')}")

            # Return full JWT payload (includes group_id, role, etc.)
            return payload

        except jwt.ExpiredSignatureError:
            logger.warning("JWT token expired")
            return None

        except jwt.InvalidTokenError as e:
            logger.warning(f"Invalid JWT token: {str(e)}")
            return None

        except Exception as e:
            logger.error(f"JWT authentication error: {e}")
            return None

    async def _get_daily_usage(self, user_id: str, date_str: str) -> int:
        """
        Get daily usage from Redis with Cold Start handling.

        Returns: current token usage (int)
        """
        redis_key = f"usage:daily:{user_id}:{date_str}"

        # Try Redis first
        usage_str = await redis_manager.redis.get(redis_key)
        if usage_str is not None:
            return int(usage_str)

        # Cold Start: Need to initialize from PostgreSQL
        logger.debug(f"Cold Start: usage key not found for {user_id} on {date_str}")

        # Distributed lock to prevent race condition (with UUID for ownership)
        lock_key = f"lock:{redis_key}"
        lock_value = str(uuid.uuid4())  # Unique lock identifier
        lock_acquired = await redis_manager.redis.set(
            lock_key, lock_value, nx=True, ex=self.cold_start_lock_ttl
        )

        if not lock_acquired:
            # Another request is already initializing, wait and retry with multiple attempts
            logger.debug(f"Lock not acquired, waiting for initialization: {lock_key}")

            # Retry loop: wait up to 300ms for cache to be populated
            max_retries = 6
            for attempt in range(max_retries):
                await asyncio.sleep(0.05)  # 50ms per attempt
                usage_str = await redis_manager.redis.get(redis_key)
                if usage_str is not None:
                    logger.debug(f"Lock wait success for {redis_key} after {(attempt+1)*50}ms")
                    return int(usage_str)

            # Timeout: DB query didn't complete in 300ms, fail-open
            logger.warning(
                f"Lock wait timeout for {redis_key} after {max_retries*50}ms. "
                f"This may indicate DB performance issues. Failing open."
            )
            return 0

        # We have the lock, query PostgreSQL
        try:
            usage = await db_manager.get_daily_usage_from_db(
                user_id, date_str
            )

            # Set in Redis with staggered expiration
            midnight = self._get_next_midnight_with_stagger(user_id)
            await redis_manager.redis.set(redis_key, usage)
            await redis_manager.redis.expireat(redis_key, int(midnight.timestamp()))

            logger.info(
                f"Cold Start complete: user={user_id}, date={date_str}, usage={usage}, "
                f"expires_at={midnight.isoformat()}"
            )

            return usage

        except Exception as e:
            logger.error(f"Cold Start failed: {e}")
            # Fail-open: return 0 to allow request
            return 0

        finally:
            # Safe lock release (only if we own it)
            # Lua script ensures we don't delete another process's lock
            lua_script = """
            if redis.call("get", KEYS[1]) == ARGV[1] then
                return redis.call("del", KEYS[1])
            else
                return 0
            end
            """
            try:
                await redis_manager.redis.eval(lua_script, 1, lock_key, lock_value)
            except Exception as e:
                logger.error(f"Error releasing lock {lock_key}: {e}")

    def _get_next_midnight_with_stagger(self, user_id: str) -> datetime:
        """
        Calculate next midnight UTC with staggered offset.

        Distributes expiration over 1 hour to prevent thundering herd.
        Offset is deterministic per user_id.
        """
        now = datetime.now(timezone.utc)
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)

        # Stagger: 0-3600 seconds based on user_id hash
        user_hash = int(hashlib.md5(user_id.encode()).hexdigest(), 16)
        stagger_seconds = user_hash % 3600

        return midnight + timedelta(seconds=stagger_seconds)

    async def _get_user_policy(self, user_id: str) -> Dict[str, Any]:
        """
        Get user's policy from Redis cache + PostgreSQL fallback.

        Policy Resolution Priority: Agent > Group > User > Default

        Returns: {
            "daily_limit": int,
            "mode": "BLOCK" | "FALLBACK" | "RPM_THROTTLE",
            "fallback_model": str (if mode=FALLBACK),
            "rpm_limit": int (if mode=RPM_THROTTLE),
            "agent_id": UUID (if user belongs to agent),
            "agent_name": str,
            "agent_type": "internal_model_agent" | "external_model_agent",
            "group_id": UUID (if user belongs to team),
            "group_name": str,
            "allowed_models": list (team-level model restrictions),
            "allowed_routes": list (team-level route restrictions),
            "role": "user" | "team_admin" | "sys_admin"
        }
        """
        cache_key = f"policy:daily_limit:{user_id}"

        # Try Redis cache
        policy_json = await redis_manager.redis.get(cache_key)
        if policy_json:
            return json.loads(policy_json)

        # Cold Start: Query PostgreSQL for policy (includes agent and team info)
        logger.debug(f"Policy cache miss, querying PostgreSQL for user: {user_id}")

        try:
            db_policy = await db_manager.get_user_policy(user_id)

            # Parse allowed_models and allowed_routes from JSONB
            allowed_models = db_policy.get("allowed_models", [])
            allowed_routes = db_policy.get("allowed_routes", [])

            # Handle JSONB parsing if needed
            if isinstance(allowed_models, str):
                allowed_models = json.loads(allowed_models)
            if isinstance(allowed_routes, str):
                allowed_routes = json.loads(allowed_routes)

            # Parse model transformation fields from JSONB
            model_token_limits = db_policy.get("model_token_limits", {})
            transformation_chain = db_policy.get("transformation_chain", [])

            if isinstance(model_token_limits, str):
                model_token_limits = json.loads(model_token_limits)
            if isinstance(transformation_chain, str):
                transformation_chain = json.loads(transformation_chain)

            # Transform database format to callback format
            policy = {
                "daily_limit": db_policy.get("daily_token_limit", 0),
                "mode": db_policy.get("over_limit_action", "BLOCK"),
                "fallback_model": db_policy.get("fallback_model", ""),
                "rpm_limit": self.default_rpm_limit,
                # Agent info (for UC 1.2/1.5 logging)
                "agent_id": db_policy.get("agent_id"),
                "agent_name": db_policy.get("agent_name"),
                "agent_type": db_policy.get("agent_type"),
                # Group info (for team-based permissions and analytics)
                "group_id": db_policy.get("group_id"),
                "group_name": db_policy.get("group_name"),
                "allowed_models": allowed_models or [],
                "allowed_routes": allowed_routes or [],
                "role": db_policy.get("role", "user"),
                # Model transformation fields (Migration 004)
                "model_token_limits": model_token_limits or {},
                "transformation_chain": transformation_chain or [],
                "model_limit_period": db_policy.get("model_limit_period", "daily"),
                "enable_model_transformation": db_policy.get("enable_model_transformation", False),
            }

            # Cache for 10 minutes
            await redis_manager.redis.setex(cache_key, 600, json.dumps(policy, default=_json_default))


            logger.info(
                f"User policy loaded from DB: {user_id} → "
                f"limit={policy['daily_limit']}, mode={policy['mode']}, "
                f"agent={policy.get('agent_name', 'N/A')}, "
                f"group={policy.get('group_name', 'N/A')}, "
                f"role={policy.get('role')}"
            )
            return policy

        except Exception as e:
            logger.error(f"Failed to load user policy: {e}")
            # Fail-open: return unlimited policy
            return {
                "daily_limit": 0,  # 0 = unlimited
                "mode": "BLOCK",
                "fallback_model": "",
                "rpm_limit": self.default_rpm_limit,
                "agent_id": None,
                "agent_name": None,
                "agent_type": None,
                "group_id": None,
                "group_name": None,
                "allowed_models": [],
                "allowed_routes": [],
                "role": "user",
            }

    async def _get_group_policy(self, group_id: str) -> Dict[str, Any]:
        """
        Get group's policy from Redis cache + PostgreSQL fallback.

        JWT 인증 시 사용 - group_id로 직접 조회 (user_id 불필요)

        Returns: {
            "daily_limit": int,
            "mode": "BLOCK" | "FALLBACK" | "RPM_THROTTLE",
            "fallback_model": str,
            "rpm_limit": int,
            "allowed_models": list,
            "allowed_routes": list
        }
        """
        cache_key = f"policy:group:{group_id}"

        # Try Redis cache
        policy_json = await redis_manager.redis.get(cache_key)
        if policy_json:
            return json.loads(policy_json)

        # Cold Start: Query PostgreSQL for group policy
        logger.debug(f"Group policy cache miss, querying PostgreSQL for group: {group_id}")

        try:
            group_policy = await db_manager.get_group_by_id(group_id)

            if not group_policy:
                logger.warning(f"Group {group_id} not found in DB")
                return {
                    "daily_limit": 0,
                    "mode": "BLOCK",
                    "fallback_model": "",
                    "rpm_limit": self.default_rpm_limit,
                    "allowed_models": [],
                    "allowed_routes": [],
                }

            # Get policy details if group has policy_id
            policy_id = group_policy.get("policy_id")
            if policy_id:
                policy_details = await db_manager.get_policy_by_id(policy_id)
            else:
                policy_details = {}

            # Parse allowed_models and allowed_routes
            allowed_models = group_policy.get("allowed_models", [])
            allowed_routes = group_policy.get("allowed_routes", [])

            if isinstance(allowed_models, str):
                allowed_models = json.loads(allowed_models)
            if isinstance(allowed_routes, str):
                allowed_routes = json.loads(allowed_routes)

            # Parse model transformation fields
            model_token_limits = policy_details.get("model_token_limits", {})
            transformation_chain = policy_details.get("transformation_chain", [])

            if isinstance(model_token_limits, str):
                model_token_limits = json.loads(model_token_limits)
            if isinstance(transformation_chain, str):
                transformation_chain = json.loads(transformation_chain)

            # Build policy dict
            policy = {
                "daily_limit": policy_details.get("daily_token_limit", 0),
                "mode": policy_details.get("over_limit_action", "BLOCK"),
                "fallback_model": policy_details.get("fallback_model", ""),
                "rpm_limit": self.default_rpm_limit,
                "allowed_models": allowed_models or [],
                "allowed_routes": allowed_routes or [],
                # Model transformation fields (Migration 004)
                "model_token_limits": model_token_limits or {},
                "transformation_chain": transformation_chain or [],
                "model_limit_period": policy_details.get("model_limit_period", "daily"),
                "enable_model_transformation": policy_details.get("enable_model_transformation", False),
            }

            # Cache for 10 minutes
            await redis_manager.redis.setex(cache_key, 600, json.dumps(policy, default=_json_default))


            logger.info(f"Group policy loaded from DB: {group_id} → limit={policy['daily_limit']}")
            return policy

        except Exception as e:
            logger.error(f"Failed to load group policy for {group_id}: {e}")
            # Fail-open: return unlimited policy
            return {
                "daily_limit": 0,
                "mode": "BLOCK",
                "fallback_model": "",
                "rpm_limit": self.default_rpm_limit,
                "allowed_models": [],
                "allowed_routes": [],
            }

    async def _get_user_daily_limit(self, user_id: str) -> int:
        """Backward compatibility: Get daily limit only"""
        policy = await self._get_user_policy(user_id)
        return policy.get("daily_limit", 0)

    async def _get_time_based_policy(self, policy: Dict[str, Any], group_id: Optional[str] = None, agent_id: Optional[str] = None) -> Dict[str, Any]:
        """
        시간대별 동적 정책 적용 (P2 Feature)

        Redis에서 시간대별 스케줄 조회 후 현재 시간에 맞는 정책 오버라이드

        예시 스케줄:
        {
            "rules": [
                {
                    "name": "Business Hours",
                    "start_hour": 9,
                    "end_hour": 18,
                    "mode": "FALLBACK",
                    "fallback_model": "llama-3-8b",
                    "description": "Peak hours - use internal model"
                },
                {
                    "name": "Off Hours",
                    "start_hour": 18,
                    "end_hour": 9,
                    "mode": "ALLOW",
                    "fallback_model": null,
                    "description": "Off-peak - allow any model"
                }
            ]
        }

        Args:
            policy: 기본 정책 dict
            group_id: 그룹 ID (그룹 레벨 스케줄 조회용)
            agent_id: 에이전트 ID (에이전트 레벨 스케줄 조회용)

        Returns:
            시간대별 정책이 적용된 policy dict
        """
        current_hour = datetime.now(timezone.utc).hour

        # Priority: Agent Schedule > Group Schedule
        schedule_key = None
        if agent_id:
            schedule_key = f"policy:schedule:agent:{agent_id}"
        elif group_id:
            schedule_key = f"policy:schedule:team:{group_id}"

        if not schedule_key:
            # 스케줄 키가 없으면 기본 정책 반환
            return policy

        try:
            # Redis에서 스케줄 조회
            schedule_json = await redis_manager.redis.get(schedule_key)

            if not schedule_json:
                # 스케줄이 없으면 기본 정책 반환
                return policy

            # Decode bytes if needed (Redis can return bytes)
            if isinstance(schedule_json, bytes):
                schedule_json = schedule_json.decode('utf-8')

            schedule_config = json.loads(schedule_json)
            rules = schedule_config.get("rules", [])

            # 현재 시간에 맞는 rule 찾기
            for rule in rules:
                start_hour = rule.get("start_hour", 0)
                end_hour = rule.get("end_hour", 24)

                # Wrap-around case (e.g., 18-9 means 18:00-23:59 and 00:00-09:00)
                if start_hour > end_hour:
                    if current_hour >= start_hour or current_hour < end_hour:
                        matched_rule = rule
                        break
                else:
                    if start_hour <= current_hour < end_hour:
                        matched_rule = rule
                        break
            else:
                # 매칭되는 rule이 없으면 기본 정책 반환
                return policy

            # 시간대 정책 적용
            if "mode" in matched_rule:
                policy["mode"] = matched_rule["mode"]
            if "fallback_model" in matched_rule:
                policy["fallback_model"] = matched_rule["fallback_model"]
            if "daily_limit" in matched_rule:
                policy["daily_limit"] = matched_rule["daily_limit"]
            if "rpm_limit" in matched_rule:
                policy["rpm_limit"] = matched_rule["rpm_limit"]

            logger.info(
                f"Time-based policy applied: hour={current_hour}, rule='{matched_rule.get('name')}', "
                f"mode={policy['mode']}, fallback={policy.get('fallback_model', 'N/A')}"
            )

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse schedule JSON from {schedule_key}: {e}")
        except Exception as e:
            logger.error(f"Failed to apply time-based policy: {e}")

        return policy

    async def _emit_usage_log(
        self,
        user_id: str,
        model: str,
        tokens: Dict[str, int],
        latency_ms: int,
        metadata: Dict[str, Any],
    ):
        """
        Emit JSON log to stdout (Vector will collect).

        Fire-and-forget: No waiting, no error handling.
        """
        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": "llm_usage",
            "user_id": user_id,
            "model": model,
            "tokens": tokens,
            "latency_ms": latency_ms,
            "metadata": {
                "request_timestamp": metadata.get("_request_timestamp"),
                "usage_before": metadata.get("_usage_before"),
                "daily_limit": metadata.get("_daily_limit"),
                "policy_mode": metadata.get("_policy_mode"),
                "fallback_applied": metadata.get("_fallback_applied", False),
                "original_model": metadata.get("_original_model"),
                "rpm_throttled": metadata.get("_rpm_throttled", False),
                "rpm_count": metadata.get("_rpm_count"),
                "rpm_limit": metadata.get("_rpm_limit"),
                # Agent info (for UC 1.2/1.5 analytics)
                "agent_id": metadata.get("_agent_id"),
                "agent_name": metadata.get("_agent_name"),
                "agent_type": metadata.get("_agent_type"),
                # Group info (for team-based analytics)
                "group_id": metadata.get("_group_id"),
                "group_name": metadata.get("_group_name"),
                "role": metadata.get("_role"),
                # Session info (for session analytics)
                "session_id": metadata.get("_session_id"),
                # Telemetry info (for ROI analytics: LOC per dollar)
                "loc_added": metadata.get("_loc_added", 0),
                "loc_deleted": metadata.get("_loc_deleted", 0),
                # Cost tracking info (Migration 005)
                "request_cost_usd": metadata.get("_request_cost_usd", 0.0),
                "cost_per_1k_tokens": metadata.get("_cost_per_1k_tokens", 0.0),
                "daily_cost_before": metadata.get("_daily_cost_before", 0.0),
                "monthly_cost_before": metadata.get("_monthly_cost_before", 0.0),
                "daily_cost_limit": metadata.get("_daily_cost_limit", 0.0),
                "monthly_cost_limit": metadata.get("_monthly_cost_limit", 0.0),
                "cost_fallback_applied": metadata.get("_cost_fallback_applied", False),
                "cost_rpm_throttled": metadata.get("_cost_rpm_throttled", False),
            },
        }

        # Print to stdout (Vector will capture)
        print(json.dumps(log_entry), file=sys.stdout, flush=True)

    # ========================================================================
    # Analytics & Audit Event Emission (NEW)
    # ========================================================================

    def _generate_session_id(self, user_id: str, client_fingerprint: str) -> str:
        """
        Generate session ID from user_id and client fingerprint.

        Format: sess_{user_id_hash}_{timestamp}_{random}
        """
        user_hash = hashlib.md5(user_id.encode()).hexdigest()[:8]
        fingerprint_hash = hashlib.md5(client_fingerprint.encode()).hexdigest()[:8]
        timestamp = int(datetime.now(timezone.utc).timestamp())
        random_part = uuid.uuid4().hex[:6]

        return f"sess_{user_hash}_{fingerprint_hash}_{timestamp}_{random_part}"

    def _extract_client_fingerprint(self, data: Dict[str, Any]) -> str:
        """
        Extract client fingerprint from request metadata.

        Uses: User-Agent, IP address, and other headers
        """
        metadata = data.get("metadata", {})

        # Extract client information
        user_agent = metadata.get("_user_agent", "unknown")
        ip_address = metadata.get("_ip_address", "unknown")

        # Create fingerprint
        fingerprint_data = f"{user_agent}|{ip_address}"
        return hashlib.md5(fingerprint_data.encode()).hexdigest()

    async def _validate_client_session(self, session_id: str, user_id: str) -> bool:
        """
        Validate client-provided session ID.

        Security check: Ensure the session belongs to this user_id.

        Returns:
            True if session is valid and belongs to user_id
            False otherwise
        """
        if not session_id:
            return False

        # Check session ownership in Redis
        verify_key = f"session_verify:{session_id}"
        stored_user = await redis_manager.redis.get(verify_key)

        if stored_user:
            stored_user_str = stored_user.decode() if isinstance(stored_user, bytes) else stored_user
            if stored_user_str == user_id:
                # Valid session, extend TTL
                await redis_manager.redis.expire(verify_key, 86400)  # 24 hours
                return True

        return False

    async def _get_or_create_session(
        self,
        user_id: str,
        client_fingerprint: str,
        client_session_id: Optional[str] = None
    ) -> str:
        """
        Get existing session ID or create new one.

        Supports client-provided session IDs with security validation.

        Args:
            user_id: User identifier
            client_fingerprint: Browser/client fingerprint (IP + User-Agent)
            client_session_id: Optional session ID provided by client (e.g., X-Session-Id header)

        Returns:
            Validated session ID

        Session stored in Redis with 24-hour expiry.
        """
        # Priority 1: Client-provided session ID (if valid)
        if client_session_id:
            is_valid = await self._validate_client_session(client_session_id, user_id)
            if is_valid:
                logger.debug(f"Using client-provided session: {client_session_id}")
                return client_session_id
            else:
                logger.warning(
                    f"Client session validation failed: session={client_session_id}, user={user_id}. "
                    f"Creating new session."
                )

        # Priority 2: Fallback to fingerprint-based session
        session_key = f"session:{user_id}:{client_fingerprint}"

        # Try to get existing session
        session_id = await redis_manager.redis.get(session_key)

        if session_id:
            # Extend session TTL
            await redis_manager.redis.expire(session_key, 86400)  # 24 hours
            session_id_str = session_id.decode() if isinstance(session_id, bytes) else session_id

            # Register session ownership if client provided a new session ID
            if client_session_id and not is_valid:
                verify_key = f"session_verify:{client_session_id}"
                await redis_manager.redis.setex(verify_key, 86400, user_id)
                logger.info(f"Registered client session: {client_session_id} → user {user_id}")
                return client_session_id

            return session_id_str

        # Create new session
        # Use client-provided ID if available, otherwise generate
        if client_session_id:
            session_id = client_session_id
        else:
            session_id = self._generate_session_id(user_id, client_fingerprint)

        # Store session with both keys
        await redis_manager.redis.setex(session_key, 86400, session_id)

        # Store ownership verification
        verify_key = f"session_verify:{session_id}"
        await redis_manager.redis.setex(verify_key, 86400, user_id)

        # Emit session_start event
        await self._emit_session_event(
            session_id=session_id,
            user_id=user_id,
            action="session_start",
            metadata={
                "client_fingerprint": client_fingerprint,
                "client_provided": bool(client_session_id)
            }
        )

        logger.info(f"New session created: {session_id} (client_provided={bool(client_session_id)})")
        return session_id

    async def _emit_session_event(
        self,
        session_id: str,
        user_id: str,
        action: str,  # session_start, session_end, session_heartbeat
        metadata: Optional[Dict[str, Any]] = None
    ):
        """Emit session tracking event."""
        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": "session_event",
            "session_id": session_id,
            "user_id": user_id,
            "action": action,
            "metadata": metadata or {}
        }
        print(json.dumps(log_entry), file=sys.stdout, flush=True)

    async def _emit_api_request_event(
        self,
        user_id: str,
        endpoint: str,
        method: str,
        status_code: int,
        latency_ms: int,
        metadata: Optional[Dict[str, Any]] = None
    ):
        """Emit API request audit event."""
        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": "api_request",
            "user_id": user_id,
            "endpoint": endpoint,
            "method": method,
            "status_code": status_code,
            "latency_ms": latency_ms,
            "metadata": metadata or {}
        }
        print(json.dumps(log_entry), file=sys.stdout, flush=True)

    async def _emit_tool_permission_event(
        self,
        user_id: str,
        tool_name: str,
        decision: str,  # allowed, denied
        reason: str,
        metadata: Optional[Dict[str, Any]] = None
    ):
        """Emit tool permission decision audit event."""
        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": "tool_permission",
            "user_id": user_id,
            "tool_name": tool_name,
            "decision": decision,
            "reason": reason,
            "metadata": metadata or {}
        }
        print(json.dumps(log_entry), file=sys.stdout, flush=True)

    async def _emit_tool_execution_event(
        self,
        user_id: str,
        tool_name: str,
        status: str,  # success, failure, timeout
        execution_time_ms: int,
        metadata: Optional[Dict[str, Any]] = None
    ):
        """Emit tool execution result audit event."""
        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": "tool_execution",
            "user_id": user_id,
            "tool_name": tool_name,
            "status": status,
            "execution_time_ms": execution_time_ms,
            "metadata": metadata or {}
        }
        print(json.dumps(log_entry), file=sys.stdout, flush=True)

    async def _emit_code_modification_event(
        self,
        user_id: str,
        session_id: str,
        action: str,  # code_generated, code_edited, code_deleted
        lines_added: int,
        lines_removed: int,
        metadata: Optional[Dict[str, Any]] = None
    ):
        """Emit code modification tracking event."""
        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": "code_modification",
            "user_id": user_id,
            "session_id": session_id,
            "action": action,
            "metadata": {
                "lines_added": lines_added,
                "lines_removed": lines_removed,
                "lines_modified": metadata.get("lines_modified", 0) if metadata else 0,
                "files_changed": metadata.get("files_changed", 0) if metadata else 0,
                **(metadata or {})
            }
        }
        print(json.dumps(log_entry), file=sys.stdout, flush=True)

    async def _emit_git_activity_event(
        self,
        user_id: str,
        session_id: str,
        action: str,  # commit, pr_created, pr_merged
        metadata: Optional[Dict[str, Any]] = None
    ):
        """Emit git activity tracking event."""
        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": "git_activity",
            "user_id": user_id,
            "session_id": session_id,
            "action": action,
            "metadata": metadata or {}
        }
        print(json.dumps(log_entry), file=sys.stdout, flush=True)

    async def _emit_raw_request_event(
        self,
        user_id: str,
        model: str,
        tokens: Dict[str, int],
        latency_ms: int,
        kwargs: Dict[str, Any],
        response_obj: Any,
        metadata: Dict[str, Any],
    ):
        """
        Emit raw prompt/completion messages for session replay.

        Captures full message content → stdout → Vector → ClickHouse llm_raw_requests.
        """
        # Extract prompt messages
        messages = kwargs.get("messages", [])
        messages_json = json.dumps(messages, ensure_ascii=False) if messages else "[]"

        # Extract completion text
        completion_text = ""
        if hasattr(response_obj, "choices") and response_obj.choices:
            for choice in response_obj.choices:
                if hasattr(choice, "message") and hasattr(choice.message, "content"):
                    content = choice.message.content
                    if isinstance(content, str):
                        completion_text += content

        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": "llm_raw_request",
            "user_id": user_id,
            "team_id": metadata.get("_team_id", ""),
            "team_name": metadata.get("_team_name", ""),
            "session_id": metadata.get("_session_id", ""),
            "agent_id": metadata.get("_agent_id", ""),
            "agent_name": metadata.get("_agent_name", ""),
            "model": model,
            "prompt_tokens": tokens.get("prompt", 0),
            "completion_tokens": tokens.get("completion", 0),
            "total_tokens": tokens.get("total", 0),
            "latency_ms": latency_ms,
            "messages": messages_json,
            "completion": completion_text,
            "metadata": {
                "policy_mode": metadata.get("_policy_mode"),
                "fallback_applied": metadata.get("_fallback_applied", False),
                "original_model": metadata.get("_original_model"),
            },
        }

        print(json.dumps(log_entry, ensure_ascii=False), file=sys.stdout, flush=True)

    async def _emit_api_request_audit(
        self,
        user_id: str,
        kwargs: Dict[str, Any],
        response_obj: Any,
        start_time: float,
        end_time: float,
        metadata: Dict[str, Any]
    ):
        """
        Emit detailed API request audit event.

        Captures: endpoint, method, status, prompt/response lengths, etc.
        """
        # Calculate prompt length
        prompt_length_chars = 0
        prompt_message_count = 0
        messages = kwargs.get("messages", [])

        if isinstance(messages, list):
            prompt_message_count = len(messages)
            for msg in messages:
                if isinstance(msg, dict) and "content" in msg:
                    content = msg["content"]
                    if isinstance(content, str):
                        prompt_length_chars += len(content)
                    elif isinstance(content, list):
                        # Handle multimodal content
                        for item in content:
                            if isinstance(item, dict) and item.get("type") == "text":
                                prompt_length_chars += len(item.get("text", ""))

        # Calculate response length
        response_length_chars = 0
        if hasattr(response_obj, "choices") and response_obj.choices:
            for choice in response_obj.choices:
                if hasattr(choice, "message") and hasattr(choice.message, "content"):
                    content = choice.message.content
                    if isinstance(content, str):
                        response_length_chars += len(content)

        # Determine endpoint (default to /v1/chat/completions for LiteLLM)
        endpoint = kwargs.get("endpoint", "/v1/chat/completions")
        call_type = kwargs.get("call_type", "completion")

        if call_type == "embeddings":
            endpoint = "/v1/embeddings"
        elif call_type == "image_generation":
            endpoint = "/v1/images/generations"

        # Build audit metadata
        audit_metadata = {
            "group_id": metadata.get("_group_id"),
            "group_name": metadata.get("_group_name"),
            "role": metadata.get("_role"),
            "session_id": metadata.get("_session_id"),
            "model": kwargs.get("model", ""),
            "prompt_length_chars": prompt_length_chars,
            "prompt_message_count": prompt_message_count,
            "response_length_chars": response_length_chars,
            "user_agent": metadata.get("_user_agent"),
            "ip_address": metadata.get("_ip_address"),
            "auth_method": metadata.get("_auth_method"),
        }

        # Emit API request event
        await self._emit_api_request_event(
            user_id=user_id,
            endpoint=endpoint,
            method="POST",
            status_code=200,  # Success case only (errors handled separately)
            latency_ms=int((end_time - start_time).total_seconds() * 1000),
            metadata=audit_metadata
        )


# Singleton instance
proxy_handler_instance = EnterpriseTokenLoggerEnhanced()
