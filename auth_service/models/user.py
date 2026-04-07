"""User-related Pydantic models"""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field, EmailStr


class UserSession(BaseModel):
    """User session data stored in Redis"""
    user_id: str = Field(..., description="Unique user identifier")
    email: EmailStr = Field(..., description="User email address")
    name: str = Field(..., description="User display name")
    role: str = Field(default="internal_user", description="User role")
    created_at: str = Field(
        default_factory=lambda: datetime.utcnow().isoformat(),
        description="Session creation timestamp"
    )

    class Config:
        json_schema_extra = {
            "example": {
                "user_id": "user123",
                "email": "user@company.com",
                "name": "John Doe",
                "role": "internal_user",
                "created_at": "2026-04-06T12:00:00.000Z"
            }
        }


class UserCreate(BaseModel):
    """Request body for creating a new user"""
    user_id: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    name: Optional[str] = None
    role: str = Field(default="internal_user")

    class Config:
        json_schema_extra = {
            "example": {
                "user_id": "user123",
                "email": "user@company.com",
                "name": "John Doe",
                "role": "internal_user"
            }
        }


class UserResponse(BaseModel):
    """Response body for user operations"""
    user_id: str
    email: str
    name: str
    role: str
    created_at: Optional[str] = None

    class Config:
        json_schema_extra = {
            "example": {
                "user_id": "user123",
                "email": "user@company.com",
                "name": "John Doe",
                "role": "internal_user",
                "created_at": "2026-04-06T12:00:00.000Z"
            }
        }


class APIKeyCreate(BaseModel):
    """Request body for creating API key"""
    alias: str = Field(..., min_length=1, max_length=100, description="Key alias")
    expires: Optional[str] = Field(None, description="Expiration date (ISO format)")

    class Config:
        json_schema_extra = {
            "example": {
                "alias": "my-api-key",
                "expires": "2027-04-06T00:00:00.000Z"
            }
        }


class APIKeyResponse(BaseModel):
    """Response body for API key operations"""
    key: str = Field(..., description="Generated API key (shown once)")
    alias: str
    user_id: str
    expires: Optional[str] = None

    class Config:
        json_schema_extra = {
            "example": {
                "key": "sk-...",
                "alias": "my-api-key",
                "user_id": "user123",
                "expires": "2027-04-06T00:00:00.000Z"
            }
        }
