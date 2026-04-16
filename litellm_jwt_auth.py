"""
JWT Authentication Module for LiteLLM Proxy
Supports stateless JWT verification with JWKS local caching
"""

import jwt
from jwt import PyJWKClient
from functools import lru_cache
from typing import Dict, Optional
import logging
from datetime import datetime
import os

logger = logging.getLogger(__name__)


class JWTAuthenticator:
    """
    JWT token authenticator with JWKS local caching

    Features:
    - JWKS public key caching (no DB lookup)
    - RS256 signature verification
    - Token expiration validation
    - LRU cache for repeated token verification
    """

    def __init__(
        self,
        jwks_url: Optional[str] = None,
        issuer: Optional[str] = None,
        audience: Optional[str] = None
    ):
        """
        Initialize JWT authenticator

        Args:
            jwks_url: JWKS endpoint URL (e.g., https://idp.company.com/.well-known/jwks.json)
            issuer: Expected token issuer
            audience: Expected token audience
        """
        self.jwks_url = jwks_url or os.getenv("JWT_JWKS_URL")
        self.issuer = issuer or os.getenv("JWT_ISSUER")
        self.audience = audience or os.getenv("JWT_AUDIENCE")

        if not self.jwks_url:
            logger.warning("JWT_JWKS_URL not configured. JWT authentication will fail.")
            self.jwks_client = None
        else:
            # JWKS client with local caching
            self.jwks_client = PyJWKClient(
                self.jwks_url,
                cache_keys=True,
                max_cached_keys=100,  # Cache up to 100 public keys
                lifespan=86400  # 24 hours cache lifetime
            )
            logger.info(f"JWT authenticator initialized with JWKS URL: {self.jwks_url}")

    @lru_cache(maxsize=10000)
    def verify_token(self, token: str) -> Dict[str, any]:
        """
        Verify JWT token signature and extract payload

        Args:
            token: JWT token string

        Returns:
            dict: Token payload with user_id, email, exp, etc.

        Raises:
            jwt.ExpiredSignatureError: Token expired
            jwt.InvalidTokenError: Invalid token signature or format
        """
        if not self.jwks_client:
            raise ValueError("JWT authentication not configured (missing JWKS_URL)")

        try:
            # Get signing key from JWKS (cached)
            signing_key = self.jwks_client.get_signing_key_from_jwt(token)

            # Decode and verify token
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                issuer=self.issuer,
                audience=self.audience,
                options={
                    "verify_signature": True,
                    "verify_exp": True,
                    "verify_iss": True if self.issuer else False,
                    "verify_aud": True if self.audience else False
                }
            )

            # Extract user info
            user_id = payload.get("sub")  # Subject (employee ID or user ID)
            email = payload.get("email")
            exp = payload.get("exp")
            name = payload.get("name", payload.get("preferred_username", ""))

            # Extract group and role DIRECTLY from JWT claims (SSO에서 이미 처리됨)
            # SSO 서비스가 DB lookup 후 JWT에 group_id, role을 이미 넣어줌
            group_id = payload.get("group_id")  # BIGINT from DB
            group_name = payload.get("group_name")
            role = payload.get("role", "user")  # user | team_admin | sys_admin

            # Optional: 그룹별 모델 제한 (JWT에 포함 가능, 없으면 DB에서 조회)
            allowed_models = payload.get("allowed_models", None)

            logger.debug(f"JWT verified: user={user_id}, group={group_name} ({group_id}), role={role}")

            return {
                "user_id": user_id,
                "email": email,
                "name": name,
                "group_id": group_id,        # BIGINT from SSO
                "group_name": group_name,    # for logging
                "role": role,              # already mapped by SSO
                "allowed_models": allowed_models,  # optional
                "exp": exp,
                "raw_payload": payload
            }

        except jwt.ExpiredSignatureError:
            logger.warning(f"JWT token expired")
            raise jwt.ExpiredSignatureError("Token has expired")

        except jwt.InvalidTokenError as e:
            logger.warning(f"Invalid JWT token: {str(e)}")
            raise jwt.InvalidTokenError(f"Invalid token: {str(e)}")

        except Exception as e:
            logger.error(f"Unexpected error during JWT verification: {str(e)}")
            raise ValueError(f"JWT verification failed: {str(e)}")

    def is_token_expired(self, token: str) -> bool:
        """
        Check if token is expired without full verification

        Args:
            token: JWT token string

        Returns:
            bool: True if expired, False otherwise
        """
        try:
            # Decode without verification to check expiration only
            payload = jwt.decode(
                token,
                options={"verify_signature": False}
            )
            exp = payload.get("exp")
            if exp:
                return datetime.utcnow().timestamp() > exp
            return False
        except Exception:
            return True

    def clear_cache(self):
        """Clear LRU cache (useful for testing or forced refresh)"""
        self.verify_token.cache_clear()
        logger.info("JWT verification cache cleared")


# Global singleton instance
_jwt_authenticator: Optional[JWTAuthenticator] = None


def get_jwt_authenticator() -> JWTAuthenticator:
    """
    Get global JWT authenticator singleton

    Returns:
        JWTAuthenticator: Configured JWT authenticator instance
    """
    global _jwt_authenticator
    if _jwt_authenticator is None:
        _jwt_authenticator = JWTAuthenticator()
    return _jwt_authenticator


# Mock JWT authenticator for development/testing
class MockJWTAuthenticator:
    """
    Mock JWT authenticator for local development
    Does not verify signatures, accepts any token format
    """

    def verify_token(self, token: str) -> Dict[str, any]:
        """
        Mock verification - extracts user_id from token without validation

        For development only. Token format: "dev-{user_id}"
        Example: "dev-user123" → user_id="user123"
        """
        if token.startswith("dev-"):
            user_id = token.replace("dev-", "")
            return {
                "user_id": user_id,
                "email": f"{user_id}@mock.local",
                "name": f"Mock User {user_id}",
                "group_name": "Engineering",  # Default mock group
                "role": "user",  # Default mock role
                "exp": None,
                "raw_payload": {"sub": user_id, "mock": True}
            }
        else:
            raise jwt.InvalidTokenError("Mock JWT requires 'dev-' prefix")

    def is_token_expired(self, token: str) -> bool:
        """Mock tokens never expire"""
        return False

    def clear_cache(self):
        """No-op for mock"""
        pass


def get_mock_jwt_authenticator() -> MockJWTAuthenticator:
    """Get mock JWT authenticator for development"""
    return MockJWTAuthenticator()
