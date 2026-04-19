"""정책 실행기 팩토리.

기존 custom_callback.py의 하드코딩된 BLOCK/FALLBACK/RPM_THROTTLE 로직을
그대로 이식하여 기능적 동등성을 유지한다.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict

from policies.base import PolicyContext, PolicyDecision, PolicyResult

logger = logging.getLogger(__name__)


class _TokenLimitExecutor:
    """일일 토큰 한도 및 RPM throttle을 처리하는 기본 실행기."""

    def __init__(self, policy_config: Dict[str, Any], default_rpm_limit: int):
        self._policy_config = policy_config
        self._default_rpm_limit = default_rpm_limit

    async def execute(self, context: PolicyContext) -> PolicyResult:
        daily_limit = context.daily_limit
        current_usage = context.current_usage

        # 한도 없음 또는 아직 한도 미만이면 통과
        if daily_limit <= 0 or current_usage < daily_limit:
            return PolicyResult(decision=PolicyDecision.ALLOW)

        mode = self._policy_config.get("mode", "BLOCK")
        fallback_model = self._policy_config.get("fallback_model", "")
        rpm_limit = self._policy_config.get("rpm_limit", self._default_rpm_limit)

        logger.warning(
            f"Daily limit exceeded: user={context.user_id}, "
            f"usage={current_usage}, limit={daily_limit}, mode={mode}"
        )

        if mode == "BLOCK":
            return PolicyResult(
                decision=PolicyDecision.BLOCK,
                error_code=429,
                error_message=(
                    f"Daily token limit exceeded. "
                    f"Used: {current_usage:,}, Limit: {daily_limit:,}. "
                    f"Resets at midnight UTC."
                ),
            )

        if mode == "FALLBACK" and fallback_model:
            original_model = context.model
            logger.info(
                f"Switching to fallback model: {original_model} → {fallback_model} "
                f"(user={context.user_id}, usage={current_usage}/{daily_limit})"
            )
            return PolicyResult(
                decision=PolicyDecision.TRANSFORM,
                new_model=fallback_model,
                metadata_updates={
                    "_fallback_applied": True,
                    "_original_model": original_model,
                },
            )

        if mode == "RPM_THROTTLE":
            current_minute = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
            rpm_key = f"rpm:{context.user_id}:{current_minute}"
            redis = context.redis_manager.redis

            rpm_count = await redis.incr(rpm_key)
            if rpm_count == 1:
                await redis.expire(rpm_key, 60)

            if rpm_count > rpm_limit:
                return PolicyResult(
                    decision=PolicyDecision.BLOCK,
                    error_code=429,
                    error_message=(
                        f"Daily token limit ({daily_limit:,}) exceeded. "
                        f"Currently limited to {rpm_limit} requests per minute. "
                        f"Resets at midnight UTC."
                    ),
                )

            logger.info(
                f"RPM throttling: user={context.user_id}, "
                f"requests={rpm_count}/{rpm_limit} this minute"
            )
            return PolicyResult(
                decision=PolicyDecision.ALLOW,
                metadata_updates={
                    "_rpm_throttled": True,
                    "_rpm_count": rpm_count,
                    "_rpm_limit": rpm_limit,
                },
            )

        # 알 수 없는 mode 또는 fallback_model 누락 → 기본 BLOCK
        return PolicyResult(
            decision=PolicyDecision.BLOCK,
            error_code=429,
            error_message=(
                f"Daily token limit exceeded. "
                f"Used: {current_usage:,}, Limit: {daily_limit:,}"
            ),
        )


class PolicyFactory:
    """정책 설정으로부터 실행기를 만든다."""

    @staticmethod
    def create_executor(policy_config: Dict[str, Any], default_rpm_limit: int) -> _TokenLimitExecutor:
        return _TokenLimitExecutor(policy_config, default_rpm_limit)
