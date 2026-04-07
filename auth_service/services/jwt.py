"""
JWT Token Generation Service
Issues JWT tokens for authenticated users
"""

import jwt
from datetime import datetime, timedelta
from typing import Dict, Optional
import os
import logging

logger = logging.getLogger(__name__)


class JWTService:
    """
    JWT token generation service

    Issues JWT tokens with RS256 signature for authenticated users.
    These tokens are used for API authentication with LiteLLM proxy.
    """

    def __init__(
        self,
        private_key: Optional[str] = None,
        issuer: Optional[str] = None,
        audience: Optional[str] = None,
        expiration_minutes: int = 60
    ):
        """
        Initialize JWT service

        Args:
            private_key: RSA private key for signing (PEM format)
            issuer: Token issuer (e.g., "https://auth.company.com")
            audience: Token audience (e.g., "https://api.company.com")
            expiration_minutes: Token expiration time in minutes (default: 60)
        """
        self.private_key = private_key or os.getenv("JWT_PRIVATE_KEY")
        self.issuer = issuer or os.getenv("JWT_ISSUER", "llm-gateway-auth-service")
        self.audience = audience or os.getenv("JWT_AUDIENCE", "llm-gateway-api")
        self.expiration_minutes = expiration_minutes

        # For development: use HS256 with secret if no private key provided
        self.secret = os.getenv("JWT_SECRET", "dev-secret-change-in-production")
        self.algorithm = "RS256" if self.private_key else "HS256"

        if not self.private_key:
            logger.warning(
                "JWT_PRIVATE_KEY not configured. Using HS256 with secret "
                "(not recommended for production)"
            )

    def create_token(
        self,
        user_id: str,
        email: str,
        role: Optional[str] = None,
        exp_minutes: Optional[int] = None
    ) -> str:
        """
        Create JWT token for authenticated user

        Args:
            user_id: User identifier (employee ID)
            email: User email address
            role: User role (e.g., "internal_user", "proxy_admin")
            exp_minutes: Custom expiration time (overrides default)

        Returns:
            str: Signed JWT token
        """
        now = datetime.utcnow()
        exp_time = now + timedelta(minutes=exp_minutes or self.expiration_minutes)

        payload = {
            "sub": user_id,  # Standard claim: subject (user ID)
            "email": email,
            "role": role or "internal_user",
            "iat": int(now.timestamp()),  # Issued at
            "exp": int(exp_time.timestamp()),  # Expiration
            "iss": self.issuer,  # Issuer
            "aud": self.audience  # Audience
        }

        try:
            if self.algorithm == "RS256":
                token = jwt.encode(payload, self.private_key, algorithm="RS256")
            else:
                token = jwt.encode(payload, self.secret, algorithm="HS256")

            logger.info(f"JWT token created for user: {user_id}, expires at: {exp_time}")
            return token

        except Exception as e:
            logger.error(f"Failed to create JWT token: {str(e)}")
            raise ValueError(f"JWT token creation failed: {str(e)}")

    def create_refresh_token(
        self,
        user_id: str,
        email: str,
        exp_days: int = 30
    ) -> str:
        """
        Create long-lived refresh token

        Args:
            user_id: User identifier
            email: User email
            exp_days: Expiration in days (default: 30)

        Returns:
            str: Signed refresh token
        """
        now = datetime.utcnow()
        exp_time = now + timedelta(days=exp_days)

        payload = {
            "sub": user_id,
            "email": email,
            "type": "refresh",
            "iat": int(now.timestamp()),
            "exp": int(exp_time.timestamp()),
            "iss": self.issuer,
            "aud": self.audience
        }

        try:
            if self.algorithm == "RS256":
                token = jwt.encode(payload, self.private_key, algorithm="RS256")
            else:
                token = jwt.encode(payload, self.secret, algorithm="HS256")

            logger.info(f"Refresh token created for user: {user_id}, expires at: {exp_time}")
            return token

        except Exception as e:
            logger.error(f"Failed to create refresh token: {str(e)}")
            raise ValueError(f"Refresh token creation failed: {str(e)}")


# Global singleton
_jwt_service: Optional[JWTService] = None


def get_jwt_service() -> JWTService:
    """Get global JWT service singleton"""
    global _jwt_service
    if _jwt_service is None:
        _jwt_service = JWTService()
    return _jwt_service
