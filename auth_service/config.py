"""
Configuration management for Auth Service
Centralized environment variable handling with validation
"""

import os
import secrets
from typing import Optional
from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings with environment variable support"""

    # Environment
    environment: str = Field(default="dev", env="ENVIRONMENT")
    debug: bool = Field(default=False, env="DEBUG")

    # SSO Configuration
    sso_mock: bool = Field(default=True, env="SSO_MOCK")
    sso_authorize_url: Optional[str] = Field(default=None, env="SSO_AUTHORIZE_URL")
    sso_token_url: Optional[str] = Field(default=None, env="SSO_TOKEN_URL")
    sso_userinfo_url: Optional[str] = Field(default=None, env="SSO_USERINFO_URL")
    sso_issuer: Optional[str] = Field(default=None, env="SSO_ISSUER")
    sso_client_id: Optional[str] = Field(default=None, env="SSO_CLIENT_ID")
    sso_client_secret: Optional[str] = Field(default=None, env="SSO_CLIENT_SECRET")

    # SSO Request Parameters (OIDC)
    sso_response_type: str = Field(default="code", env="SSO_RESPONSE_TYPE")
    sso_scope: str = Field(default="openid email profile", env="SSO_SCOPE")
    sso_prompt: Optional[str] = Field(default=None, env="SSO_PROMPT")  # none, login, consent, select_account
    sso_access_type: Optional[str] = Field(default=None, env="SSO_ACCESS_TYPE")  # offline (for refresh_token)
    sso_additional_params: Optional[str] = Field(default=None, env="SSO_ADDITIONAL_PARAMS")  # JSON format

    # Redis
    redis_url: str = Field(default="redis://localhost:6379", env="REDIS_URL")

    # PostgreSQL
    postgres_host: str = Field(default="localhost", env="POSTGRES_HOST")
    postgres_port: int = Field(default=5432, env="POSTGRES_PORT")
    postgres_db: str = Field(default="llm_gateway", env="POSTGRES_DB")
    postgres_user: str = Field(default="postgres", env="POSTGRES_USER")
    postgres_password: str = Field(default="", env="POSTGRES_PASSWORD")

    # LiteLLM
    litellm_proxy_url: str = Field(default="http://localhost:4000", env="LITELLM_PROXY_URL")
    litellm_public_url: Optional[str] = Field(default=None, env="LITELLM_PUBLIC_URL")
    litellm_master_key: str = Field(default="", env="LITELLM_MASTER_KEY")

    # Session
    session_secret: str = Field(
        default_factory=lambda: secrets.token_hex(32),
        env="SESSION_SECRET"
    )
    session_ttl: int = Field(default=3600, env="SESSION_TTL")
    auth_service_url: str = Field(default="http://localhost:8000", env="AUTH_SERVICE_URL")

    # User defaults
    default_user_role: str = Field(default="internal_user", env="DEFAULT_USER_ROLE")

    # Rate Limit defaults (must match LiteLLM)
    daily_token_bucket: int = Field(default=6_000_000, env="DAILY_TOKEN_BUCKET")
    throttled_rpm: int = Field(default=12, env="THROTTLED_RPM")

    # Server
    host: str = Field(default="0.0.0.0", env="HOST")
    port: int = Field(default=8000, env="PORT")
    workers: int = Field(default=1, env="WORKERS")

    @property
    def is_production(self) -> bool:
        """Check if running in production mode"""
        return self.environment == "production"

    @property
    def sso_redirect_uri(self) -> str:
        """SSO redirect URI (callback endpoint)"""
        return f"{self.auth_service_url}/auth/callback"

    @property
    def sso_logout_redirect_uri(self) -> str:
        """SSO logout redirect URI"""
        return f"{self.auth_service_url}/auth/logout"

    @property
    def litellm_public_url_resolved(self) -> str:
        """Resolved public URL for LiteLLM"""
        return self.litellm_public_url or self.litellm_proxy_url

    def get_sso_additional_params(self) -> dict:
        """Parse additional SSO parameters from JSON string"""
        if not self.sso_additional_params:
            return {}
        try:
            import json
            return json.loads(self.sso_additional_params)
        except Exception:
            return {}

    def validate_sso_config(self) -> bool:
        """Validate SSO configuration for production"""
        if self.sso_mock:
            return True

        required = [
            self.sso_authorize_url,
            self.sso_token_url,
            self.sso_userinfo_url,
            self.sso_client_id,
            self.sso_client_secret,
        ]
        return all(required)

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False


# Singleton settings instance
settings = Settings()
