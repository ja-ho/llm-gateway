"""Rate limit policy models"""

from typing import Optional
from pydantic import BaseModel, Field


class RateLimitPolicy(BaseModel):
    """Rate limit policy configuration"""
    daily_token_bucket: int = Field(
        ...,
        ge=1000,
        description="Daily token limit per user"
    )
    rpm_limit: int = Field(
        ...,
        ge=1,
        description="Requests per minute when limit exceeded"
    )

    class Config:
        json_schema_extra = {
            "example": {
                "daily_token_bucket": 6000000,
                "rpm_limit": 12
            }
        }


class PolicyUpdate(BaseModel):
    """Request body for updating rate limit policy"""
    daily_token_bucket: int = Field(..., ge=1000)
    rpm_limit: int = Field(..., ge=1)
    apply_immediately: bool = Field(
        default=False,
        description="Apply now (true) or schedule for midnight (false)"
    )

    class Config:
        json_schema_extra = {
            "example": {
                "daily_token_bucket": 8000000,
                "rpm_limit": 15,
                "apply_immediately": False
            }
        }


class PolicyResponse(BaseModel):
    """Response body for policy operations"""
    current: RateLimitPolicy
    pending: Optional[RateLimitPolicy] = None
    message: Optional[str] = None

    class Config:
        json_schema_extra = {
            "example": {
                "current": {
                    "daily_token_bucket": 6000000,
                    "rpm_limit": 12
                },
                "pending": {
                    "daily_token_bucket": 8000000,
                    "rpm_limit": 15
                },
                "message": "Policy scheduled for midnight"
            }
        }
