"""
Unit tests for auth_service (SSO, JWT, team management).
"""

import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
import jwt


@pytest.mark.unit
@pytest.mark.auth
class TestJWTGeneration:
    """Test JWT token generation and validation."""

    def test_generate_jwt_token(self, sample_user):
        """Test JWT token generation with RS256."""
        from auth_service.utils.jwt_utils import generate_jwt_token

        # Mock RSA private key
        with patch("auth_service.utils.jwt_utils.get_private_key") as mock_key:
            mock_key.return_value = "mock-private-key"

            with patch("jwt.encode") as mock_encode:
                mock_encode.return_value = "mock.jwt.token"

                token = generate_jwt_token(
                    user_id=sample_user["user_id"],
                    email=sample_user["email"],
                    role=sample_user["role"]
                )

                assert token == "mock.jwt.token"
                mock_encode.assert_called_once()

                # Verify payload structure
                call_args = mock_encode.call_args
                payload = call_args[0][0]
                assert payload["user_id"] == sample_user["user_id"]
                assert payload["email"] == sample_user["email"]
                assert payload["role"] == sample_user["role"]
                assert "exp" in payload
                assert "iat" in payload

    def test_jwt_token_expiration(self, sample_user):
        """Test JWT token includes correct expiration time."""
        from auth_service.utils.jwt_utils import generate_jwt_token

        with patch("auth_service.utils.jwt_utils.get_private_key"):
            with patch("jwt.encode") as mock_encode:
                mock_encode.return_value = "token"

                # Generate token with 1 hour expiration
                generate_jwt_token(
                    user_id=sample_user["user_id"],
                    email=sample_user["email"],
                    role=sample_user["role"],
                    expires_delta=timedelta(hours=1)
                )

                payload = mock_encode.call_args[0][0]
                exp_time = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
                iat_time = datetime.fromtimestamp(payload["iat"], tz=timezone.utc)

                # Expiration should be ~1 hour after issued time
                delta = (exp_time - iat_time).total_seconds()
                assert 3590 <= delta <= 3610  # Allow 10s tolerance

    def test_validate_jwt_token_success(self, sample_jwt_token):
        """Test JWT token validation success."""
        from auth_service.utils.jwt_utils import validate_jwt_token

        with patch("auth_service.utils.jwt_utils.get_public_key"):
            with patch("jwt.decode") as mock_decode:
                mock_decode.return_value = {
                    "user_id": "user-123",
                    "email": "test@example.com",
                    "role": "user",
                    "exp": 9999999999,
                }

                payload = validate_jwt_token(sample_jwt_token)

                assert payload is not None
                assert payload["user_id"] == "user-123"
                mock_decode.assert_called_once()

    def test_validate_jwt_token_expired(self, sample_jwt_token):
        """Test JWT token validation failure (expired)."""
        from auth_service.utils.jwt_utils import validate_jwt_token

        with patch("auth_service.utils.jwt_utils.get_public_key"):
            with patch("jwt.decode") as mock_decode:
                mock_decode.side_effect = jwt.ExpiredSignatureError()

                payload = validate_jwt_token(sample_jwt_token)

                assert payload is None


@pytest.mark.unit
@pytest.mark.auth
class TestSSOIntegration:
    """Test SSO integration (Keycloak, Azure AD, Okta)."""

    @pytest.mark.asyncio
    async def test_sso_callback_success(self, sample_user, mock_postgres, mock_redis):
        """Test SSO callback creates/updates user."""
        from auth_service.services.sso_service import process_sso_callback

        with patch("auth_service.services.sso_service.get_db", return_value=mock_postgres):
            with patch("auth_service.services.sso_service.get_redis", return_value=mock_redis):
                # Mock SSO user info
                sso_user_info = {
                    "sub": "sso-user-123",
                    "email": "test@example.com",
                    "name": "Test User",
                    "email_verified": True,
                }

                user = await process_sso_callback(sso_user_info)

                assert user is not None
                assert user["email"] == "test@example.com"

                # Verify user was created/updated in DB
                mock_postgres.execute.assert_called()

    @pytest.mark.asyncio
    async def test_sso_callback_auto_provisioning(self, mock_postgres):
        """Test SSO auto-provisioning for new users."""
        from auth_service.services.sso_service import auto_provision_user

        with patch("auth_service.services.sso_service.get_db", return_value=mock_postgres):
            new_user_info = {
                "email": "newuser@example.com",
                "name": "New User",
                "sso_provider": "keycloak",
            }

            user_id = await auto_provision_user(new_user_info)

            assert user_id is not None
            assert user_id.startswith("user-")

            # Verify INSERT was called
            mock_postgres.execute.assert_called()
            call_args = str(mock_postgres.execute.call_args)
            assert "INSERT INTO users" in call_args


@pytest.mark.unit
@pytest.mark.auth
class TestTeamManagement:
    """Test team-based access control."""

    @pytest.mark.asyncio
    async def test_create_team(self, sample_team, mock_postgres):
        """Test team creation."""
        from auth_service.services.team_service import create_team

        with patch("auth_service.services.team_service.get_db", return_value=mock_postgres):
            team_id = await create_team(
                name=sample_team["name"],
                description=sample_team["description"],
                daily_token_limit=sample_team["daily_token_limit"],
            )

            assert team_id is not None
            mock_postgres.execute.assert_called()

    @pytest.mark.asyncio
    async def test_get_team_policy(self, sample_team, mock_postgres):
        """Test retrieving team policy."""
        from auth_service.services.team_service import get_team_policy

        # Mock DB response
        async def mock_fetchrow(*args, **kwargs):
            return sample_team

        mock_postgres.fetchrow = mock_fetchrow

        with patch("auth_service.services.team_service.get_db", return_value=mock_postgres):
            policy = await get_team_policy(sample_team["team_id"])

            assert policy is not None
            assert policy["daily_token_limit"] == sample_team["daily_token_limit"]
            assert policy["rate_limit_rpm"] == sample_team["rate_limit_rpm"]

    @pytest.mark.asyncio
    async def test_assign_user_to_team(self, sample_user, sample_team, mock_postgres):
        """Test assigning user to team."""
        from auth_service.services.team_service import assign_user_to_team

        with patch("auth_service.services.team_service.get_db", return_value=mock_postgres):
            success = await assign_user_to_team(
                user_id=sample_user["user_id"],
                team_id=sample_team["team_id"]
            )

            assert success is True
            mock_postgres.execute.assert_called()

    @pytest.mark.asyncio
    async def test_team_allowed_models(self, sample_team, mock_postgres):
        """Test team-level allowed models restriction."""
        from auth_service.services.team_service import check_model_allowed

        async def mock_fetchrow(*args, **kwargs):
            return sample_team

        mock_postgres.fetchrow = mock_fetchrow

        with patch("auth_service.services.team_service.get_db", return_value=mock_postgres):
            # Allowed model
            allowed = await check_model_allowed(
                team_id=sample_team["team_id"],
                model="claude-3-5-sonnet-20241022"
            )
            assert allowed is True

            # Disallowed model
            allowed = await check_model_allowed(
                team_id=sample_team["team_id"],
                model="gpt-4"
            )
            assert allowed is False


@pytest.mark.unit
@pytest.mark.auth
class TestAgentManagement:
    """Test agent-based policies."""

    @pytest.mark.asyncio
    async def test_create_agent(self, sample_agent, mock_postgres):
        """Test agent creation with team assignment."""
        from auth_service.services.agent_service import create_agent

        with patch("auth_service.services.agent_service.get_db", return_value=mock_postgres):
            agent_id = await create_agent(
                name=sample_agent["name"],
                team_id=sample_agent["team_id"],
                daily_token_limit=sample_agent["daily_token_limit"],
            )

            assert agent_id is not None
            assert agent_id.startswith("agent-")
            mock_postgres.execute.assert_called()

    @pytest.mark.asyncio
    async def test_get_agent_policy(self, sample_agent, mock_postgres):
        """Test retrieving agent-specific policy."""
        from auth_service.services.agent_service import get_agent_policy

        async def mock_fetchrow(*args, **kwargs):
            return sample_agent

        mock_postgres.fetchrow = mock_fetchrow

        with patch("auth_service.services.agent_service.get_db", return_value=mock_postgres):
            policy = await get_agent_policy(sample_agent["agent_id"])

            assert policy is not None
            assert policy["rate_limit_mode"] == "FALLBACK"
            assert "claude-3-5-sonnet-20241022" in policy["allowed_models"]

    @pytest.mark.asyncio
    async def test_agent_policy_inheritance(self, sample_agent, sample_team, mock_postgres):
        """Test agent policy inherits from team if not overridden."""
        from auth_service.services.agent_service import get_effective_policy

        async def mock_fetch_agent(*args, **kwargs):
            return {**sample_agent, "daily_token_limit": None}  # Not set

        async def mock_fetch_team(*args, **kwargs):
            return sample_team

        with patch("auth_service.services.agent_service.get_db", return_value=mock_postgres):
            with patch("auth_service.services.agent_service.get_agent") as mock_get_agent:
                with patch("auth_service.services.agent_service.get_team") as mock_get_team:
                    mock_get_agent.return_value = await mock_fetch_agent()
                    mock_get_team.return_value = await mock_fetch_team()

                    policy = await get_effective_policy(sample_agent["agent_id"])

                    # Should inherit team limit
                    assert policy["daily_token_limit"] == sample_team["daily_token_limit"]


@pytest.mark.unit
@pytest.mark.auth
class TestRoleBasedAccess:
    """Test RBAC (Role-Based Access Control)."""

    def test_admin_role_permissions(self):
        """Test admin role has all permissions."""
        from auth_service.utils.permissions import has_permission

        assert has_permission("admin", "create_team") is True
        assert has_permission("admin", "delete_user") is True
        assert has_permission("admin", "view_all_logs") is True

    def test_user_role_permissions(self):
        """Test user role has limited permissions."""
        from auth_service.utils.permissions import has_permission

        assert has_permission("user", "create_team") is False
        assert has_permission("user", "view_own_usage") is True
        assert has_permission("user", "use_api") is True

    def test_team_admin_role_permissions(self):
        """Test team_admin role has team-level permissions."""
        from auth_service.utils.permissions import has_permission

        assert has_permission("team_admin", "manage_team_users") is True
        assert has_permission("team_admin", "view_team_usage") is True
        assert has_permission("team_admin", "delete_user") is False
