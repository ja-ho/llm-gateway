"""
JWT Generator for SSO Service
Generates enriched JWTs with team_id, role, and permissions
"""

import jwt
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Optional
import os

logger = logging.getLogger(__name__)


class JWTGenerator:
    """
    Generate JWTs with enriched claims (team_id, role, permissions)

    Internal SSO mode: Self-signed JWTs with RS256
    External SSO mode: Re-sign external JWT with enriched claims
    """

    def __init__(
        self,
        private_key_path: Optional[str] = None,
        issuer: Optional[str] = None,
        audience: Optional[str] = None,
        expiry_hours: int = 24
    ):
        """
        Initialize JWT generator

        Args:
            private_key_path: Path to RS256 private key (PEM format)
            issuer: JWT issuer (iss claim)
            audience: JWT audience (aud claim)
            expiry_hours: Token expiry in hours (default: 24h)
        """
        self.private_key_path = private_key_path or os.getenv("JWT_PRIVATE_KEY_PATH", "keys/jwt-private.pem")
        self.issuer = issuer or os.getenv("JWT_ISSUER", "llm-gateway-sso")
        self.audience = audience or os.getenv("JWT_AUDIENCE", "llm-gateway-proxy")
        self.expiry_hours = expiry_hours

        # Load private key
        try:
            with open(self.private_key_path, "r") as f:
                self.private_key = f.read()
            logger.info(f"JWT private key loaded from {self.private_key_path}")
        except FileNotFoundError:
            logger.warning(f"JWT private key not found at {self.private_key_path}. JWT signing will fail.")
            self.private_key = None

    def generate_token(
        self,
        user_id: str,
        email: str,
        name: str,
        team_id: Optional[str] = None,
        team_name: Optional[str] = None,
        role: str = "user",
        allowed_models: Optional[list] = None,
        custom_claims: Optional[Dict[str, Any]] = None,
        expiry_hours: Optional[int] = None
    ) -> str:
        """
        Generate enriched JWT with team and permission info

        Args:
            user_id: User identifier (employee ID)
            email: User email
            name: User display name
            team_id: Team UUID (from database)
            team_name: Team name (for logging/display)
            role: User role (user, team_admin, sys_admin)
            allowed_models: List of allowed models (optional, overrides team policy)
            custom_claims: Additional custom claims
            expiry_hours: Custom token expiry in hours (overrides default if provided)

        Returns:
            Signed JWT string

        Raises:
            ValueError: If private key not loaded
        """
        if not self.private_key:
            raise ValueError("JWT private key not loaded. Cannot sign tokens.")

        now = datetime.now(timezone.utc)
        # Use custom expiry if provided, otherwise use default
        hours = expiry_hours if expiry_hours is not None else self.expiry_hours
        exp = now + timedelta(hours=hours)

        # Standard claims
        payload = {
            # Standard JWT claims
            "iss": self.issuer,
            "aud": self.audience,
            "sub": user_id,
            "iat": int(now.timestamp()),
            "exp": int(exp.timestamp()),
            "nbf": int(now.timestamp()),

            # User info
            "email": email,
            "name": name,

            # Enriched claims (LLM Gateway specific)
            "user_id": user_id,  # Duplicate for easy access
            "team_id": team_id,
            "team_name": team_name,
            "role": role,
        }

        # Optional: allowed_models (overrides team policy in proxy)
        if allowed_models is not None:
            payload["allowed_models"] = allowed_models

        # Custom claims
        if custom_claims:
            payload.update(custom_claims)

        # Sign with RS256
        token = jwt.encode(payload, self.private_key, algorithm="RS256")

        logger.info(
            f"Generated JWT for user={user_id}, team={team_name} ({team_id}), "
            f"role={role}, exp={exp.isoformat()}"
        )

        return token

    def enrich_external_jwt(
        self,
        external_payload: Dict[str, Any],
        team_id: str,
        team_name: str,
        role: str,
        allowed_models: Optional[list] = None,
        expiry_hours: Optional[int] = None
    ) -> str:
        """
        Re-sign external JWT with enriched claims

        Used when integrating with external SSO (Keycloak, Okta, etc.)
        Keeps original claims, adds team_id, role, etc.

        Args:
            external_payload: Original JWT payload from external SSO
            team_id: Team UUID from database lookup
            team_name: Team name from database
            role: Mapped role from database
            allowed_models: Optional model restrictions
            expiry_hours: Custom token expiry in hours (overrides default if provided)

        Returns:
            Re-signed JWT with enriched claims
        """
        if not self.private_key:
            raise ValueError("JWT private key not loaded. Cannot sign tokens.")

        now = datetime.now(timezone.utc)
        # Use custom expiry if provided, otherwise use default
        hours = expiry_hours if expiry_hours is not None else self.expiry_hours
        exp = now + timedelta(hours=hours)

        # Preserve original claims
        payload = external_payload.copy()

        # Override timing claims
        payload.update({
            "iss": self.issuer,  # Re-issue as our SSO
            "aud": self.audience,
            "iat": int(now.timestamp()),
            "exp": int(exp.timestamp()),
        })

        # Add enriched claims
        payload.update({
            "user_id": payload.get("sub"),
            "team_id": team_id,
            "team_name": team_name,
            "role": role,
        })

        if allowed_models is not None:
            payload["allowed_models"] = allowed_models

        # Re-sign with our private key
        token = jwt.encode(payload, self.private_key, algorithm="RS256")

        logger.info(
            f"Enriched external JWT for user={payload.get('sub')}, "
            f"team={team_name}, role={role}"
        )

        return token


# Global singleton
_jwt_generator: Optional[JWTGenerator] = None


def get_jwt_generator() -> JWTGenerator:
    """Get global JWT generator singleton"""
    global _jwt_generator
    if _jwt_generator is None:
        _jwt_generator = JWTGenerator()
    return _jwt_generator


# Mock JWT generator for development (no crypto)
class MockJWTGenerator:
    """
    Mock JWT generator for development
    Generates unsigned tokens (for testing only)
    """

    def generate_token(self, user_id: str, email: str, name: str, **kwargs) -> str:
        """Generate mock token (dev-{user_id})"""
        return f"dev-{user_id}"

    def enrich_external_jwt(self, external_payload: Dict[str, Any], **kwargs) -> str:
        """Mock enrichment"""
        user_id = external_payload.get("sub", "unknown")
        return f"dev-{user_id}"


def get_mock_jwt_generator() -> MockJWTGenerator:
    """Get mock JWT generator for development"""
    return MockJWTGenerator()
