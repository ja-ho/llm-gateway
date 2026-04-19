"""정책 시스템 공용 타입 정의."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional


class PolicyDecision(Enum):
    """정책 실행 결과의 판정 종류."""

    ALLOW = "ALLOW"
    BLOCK = "BLOCK"
    TRANSFORM = "TRANSFORM"


@dataclass
class PolicyContext:
    """정책 실행기가 판정에 사용하는 입력 컨텍스트."""

    user_id: str
    model: str
    current_usage: int
    daily_limit: int
    policy_config: Dict[str, Any]
    metadata: Dict[str, Any]
    redis_manager: Any
    group_id: Optional[str] = None
    group_name: Optional[str] = None


@dataclass
class PolicyResult:
    """정책 실행 결과. caller가 이 값을 보고 후속 효과를 결정한다."""

    decision: PolicyDecision
    error_code: Optional[int] = None
    error_message: Optional[str] = None
    new_model: Optional[str] = None
    metadata_updates: Dict[str, Any] = field(default_factory=dict)
