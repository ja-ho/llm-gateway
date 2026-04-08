"""SSO authentication service"""

import secrets
import logging
from typing import Dict, Any, Optional
import httpx

from auth_service.config import settings

logger = logging.getLogger(__name__)


class SSOService:
    """Handle SSO authentication (OIDC/SAML)"""

    def __init__(self):
        self.mock_mode = settings.sso_mock
        self.authorize_url = settings.sso_authorize_url
        self.token_url = settings.sso_token_url
        self.userinfo_url = settings.sso_userinfo_url
        self.client_id = settings.sso_client_id
        self.client_secret = settings.sso_client_secret
        self.redirect_uri = settings.sso_redirect_uri

    def get_mock_user(self) -> Dict[str, Any]:
        """Get mock user for development"""
        return {
            "user_id": "mock.user",
            "username": "mock.user",
            "email": "mock@company.com",
            "name": "Mock User",
            "role": "proxy_admin",  # Changed to admin for testing
            "team_name": "Engineering",  # Mock team
        }

    def build_authorize_url(self, state: str) -> str:
        """
        Build SSO authorization URL with configurable parameters

        Args:
            state: CSRF protection state token

        Returns:
            Authorization URL for redirect

        Note:
            All parameters are configurable via environment variables:
            - SSO_RESPONSE_TYPE (default: "code")
            - SSO_SCOPE (default: "openid email profile")
            - SSO_PROMPT (optional: none, login, consent, select_account)
            - SSO_ACCESS_TYPE (optional: offline for refresh_token)
            - SSO_ADDITIONAL_PARAMS (optional: JSON string for custom params)
        """
        if not self.authorize_url:
            raise ValueError("SSO authorize URL not configured")

        # Required parameters
        params = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": settings.sso_response_type,
            "scope": settings.sso_scope,
            "state": state,
        }

        # Optional parameters (only add if configured)
        if settings.sso_prompt:
            params["prompt"] = settings.sso_prompt

        if settings.sso_access_type:
            params["access_type"] = settings.sso_access_type

        # Additional custom parameters (from JSON config)
        additional_params = settings.get_sso_additional_params()
        if additional_params:
            params.update(additional_params)

        # URL encode and build query string
        from urllib.parse import urlencode
        query = urlencode(params)
        return f"{self.authorize_url}?{query}"

    async def exchange_code_for_token(self, code: str) -> Dict[str, Any]:
        """
        Exchange authorization code for access token

        Args:
            code: Authorization code from SSO callback

        Returns:
            Token response (access_token, id_token, etc.)

        Raises:
            httpx.HTTPStatusError: If token exchange fails
        """
        if not self.token_url:
            raise ValueError("SSO token URL not configured")

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                self.token_url,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self.redirect_uri,
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                },
            )
            response.raise_for_status()
            logger.info("Successfully exchanged code for token")
            return response.json()

    async def get_user_info(self, access_token: str) -> Dict[str, Any]:
        """
        Get user information from SSO provider

        Args:
            access_token: Access token from token exchange

        Returns:
            User information (sub, email, name, etc.)

        Raises:
            httpx.HTTPStatusError: If userinfo request fails
        """
        if not self.userinfo_url:
            raise ValueError("SSO userinfo URL not configured")

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                self.userinfo_url,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            response.raise_for_status()
            logger.info("Successfully retrieved user info from SSO")
            return response.json()

    def extract_user_data(self, userinfo: Dict[str, Any]) -> Dict[str, Any]:
        """
        Extract and normalize user data from SSO userinfo

        Args:
            userinfo: Raw userinfo response from SSO

        Returns:
            Normalized user data (user_id, username, email, name, team_name, role)
        """
        # Extract basic user info
        # sub: Unique identifier (required by OIDC)
        # preferred_username: Human-readable username (optional but common)
        user_id = userinfo.get("sub")
        username = userinfo.get("preferred_username", user_id)  # Fallback to sub if no username
        email = userinfo.get("email", "")
        name = userinfo.get("name", "")

        # Extract team information from custom claims
        # Common OIDC claim names: team, teams, department, groups
        team_name = (
            userinfo.get("team") or
            userinfo.get("department") or
            (userinfo.get("teams", [None])[0] if isinstance(userinfo.get("teams"), list) else None)
        )

        # Extract and map roles
        # Common OIDC claim names: roles, groups, role
        roles = userinfo.get("roles", [])
        if isinstance(roles, str):
            roles = [roles]
        elif not isinstance(roles, list):
            roles = userinfo.get("groups", [])
            if isinstance(roles, str):
                roles = [roles]
            elif not isinstance(roles, list):
                roles = []

        # Map IdP roles to internal roles: user, team_admin, sys_admin
        role = "user"  # default
        if any(r in ["sys-admin", "system-admin", "proxy_admin", "admin"] for r in roles):
            role = "sys_admin"
        elif any(r in ["team-admin", "team_admin", "manager"] for r in roles):
            role = "team_admin"

        logger.info(f"Extracted SSO user data: {user_id} (username={username}), team={team_name}, role={role}")

        return {
            "user_id": user_id,
            "username": username,
            "email": email,
            "name": name,
            "team_name": team_name,
            "role": role,
        }
