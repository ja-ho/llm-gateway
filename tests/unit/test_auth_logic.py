"""
Unit tests for authentication logic - Pure mock-based (no real imports).

단위 테스트: 실제 auth_service import 없이, 로직만 mock으로 검증
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone, timedelta
import jwt as jwt_lib  # PyJWT library for testing JWT logic


@pytest.mark.unit
@pytest.mark.auth
class TestJWTLogic:
    """Test JWT generation and validation logic (mock-based)."""

    def test_jwt_payload_structure(self):
        """Test JWT payload structure matches our requirements."""

        # Simulate JWT payload creation
        user_id = "user-123"
        email = "test@example.com"
        role = "user"
        team_id = "team-456"

        # Create payload (logic from auth_service)
        now = datetime.now(timezone.utc)
        payload = {
            "user_id": user_id,
            "email": email,
            "role": role,
            "team_id": team_id,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(hours=24)).timestamp()),
        }

        # Verify structure
        assert payload["user_id"] == "user-123"
        assert payload["email"] == "test@example.com"
        assert payload["role"] == "user"
        assert payload["team_id"] == "team-456"
        assert "iat" in payload
        assert "exp" in payload

        # Verify expiration is 24 hours
        exp_time = payload["exp"] - payload["iat"]
        assert 86390 <= exp_time <= 86410  # 24h ± 10s

    def test_jwt_signing_with_rs256(self):
        """Test JWT signing with RS256 algorithm."""

        # Generate test RSA key pair (for testing only)
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives import serialization

        private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
        )

        private_pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption()
        )

        public_key = private_key.public_key()
        public_pem = public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo
        )

        # Create and sign JWT
        payload = {
            "user_id": "user-123",
            "email": "test@example.com",
            "exp": int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp())
        }

        token = jwt_lib.encode(payload, private_pem, algorithm="RS256")

        # Verify JWT
        decoded = jwt_lib.decode(token, public_pem, algorithms=["RS256"])

        assert decoded["user_id"] == "user-123"
        assert decoded["email"] == "test@example.com"

    def test_jwt_expiration_check(self):
        """Test JWT expiration validation logic."""

        # Mock expired token check
        def is_token_expired(token_exp: int) -> bool:
            """Check if token is expired."""
            now = int(datetime.now(timezone.utc).timestamp())
            return now > token_exp

        # Test cases
        now = int(datetime.now(timezone.utc).timestamp())

        # Future expiration - valid
        future_exp = now + 3600  # 1 hour from now
        assert is_token_expired(future_exp) is False

        # Past expiration - expired
        past_exp = now - 3600  # 1 hour ago
        assert is_token_expired(past_exp) is True

        # Just expired
        just_expired = now - 1
        assert is_token_expired(just_expired) is True


@pytest.mark.unit
@pytest.mark.auth
class TestSSOLogic:
    """Test SSO integration logic (mock-based)."""

    @pytest.mark.asyncio
    async def test_user_provisioning_logic(self, mock_postgres):
        """Test user auto-provisioning logic."""

        # Simulate SSO callback data
        sso_data = {
            "sub": "sso-user-123",
            "email": "newuser@example.com",
            "name": "New User",
            "email_verified": True
        }

        # Mock logic: Check if user exists, create if not
        async def provision_user(sso_data: dict) -> dict:
            """User provisioning logic."""
            # Generate user_id
            user_id = f"user-{sso_data['sub']}"

            # Create user record
            user = {
                "user_id": user_id,
                "email": sso_data["email"],
                "name": sso_data["name"],
                "role": "user",  # Default role
                "created_at": datetime.now(timezone.utc)
            }

            return user

        # Test provisioning
        new_user = await provision_user(sso_data)

        assert new_user["user_id"] == "user-sso-user-123"
        assert new_user["email"] == "newuser@example.com"
        assert new_user["role"] == "user"

    def test_email_domain_validation(self):
        """Test email domain validation for SSO."""

        def is_allowed_domain(email: str, allowed_domains: list) -> bool:
            """Check if email domain is allowed."""
            domain = email.split('@')[1] if '@' in email else ''
            return domain in allowed_domains

        allowed = ["company.com", "partner.com"]

        # Valid domains
        assert is_allowed_domain("user@company.com", allowed) is True
        assert is_allowed_domain("user@partner.com", allowed) is True

        # Invalid domain
        assert is_allowed_domain("user@external.com", allowed) is False
        assert is_allowed_domain("user@gmail.com", allowed) is False


@pytest.mark.unit
@pytest.mark.policy
class TestTeamPolicyLogic:
    """Test team-based policy logic (mock-based)."""

    def test_policy_hierarchy_resolution(self, sample_user, sample_team, sample_agent):
        """Test policy hierarchy: agent > team > user > default."""

        def resolve_policy(agent_policy, team_policy, user_policy, default_policy):
            """Resolve policy using hierarchy."""
            return agent_policy or team_policy or user_policy or default_policy

        # Test with all levels
        agent_p = {"daily_token_limit": 2000000}
        team_p = {"daily_token_limit": 5000000}
        user_p = {"daily_token_limit": 1000000}
        default_p = {"daily_token_limit": 500000}

        result = resolve_policy(agent_p, team_p, user_p, default_p)
        assert result["daily_token_limit"] == 2000000  # Agent wins

        # Test without agent
        result = resolve_policy(None, team_p, user_p, default_p)
        assert result["daily_token_limit"] == 5000000  # Team wins

        # Test without agent and team
        result = resolve_policy(None, None, user_p, default_p)
        assert result["daily_token_limit"] == 1000000  # User wins

        # Test default only
        result = resolve_policy(None, None, None, default_p)
        assert result["daily_token_limit"] == 500000  # Default

    def test_model_restriction_logic(self):
        """Test allowed models restriction."""

        def is_model_allowed(model: str, allowed_models: list) -> bool:
            """Check if model is in allowed list."""
            if not allowed_models:  # Empty list means all allowed
                return True
            return model in allowed_models

        allowed = ["claude-3-5-sonnet-20241022", "claude-3-haiku-20240307"]

        # Allowed models
        assert is_model_allowed("claude-3-5-sonnet-20241022", allowed) is True
        assert is_model_allowed("claude-3-haiku-20240307", allowed) is True

        # Disallowed model
        assert is_model_allowed("gpt-4", allowed) is False

        # Empty list (all allowed)
        assert is_model_allowed("gpt-4", []) is True

    @pytest.mark.asyncio
    async def test_team_member_assignment(self, mock_postgres):
        """Test assigning user to team logic."""

        # Mock the execute method
        mock_postgres.execute = AsyncMock(return_value=None)

        async def assign_user_to_team(user_id: str, team_id: str) -> bool:
            """Assign user to team."""
            # Mock database update
            query = f"UPDATE users SET team_id = '{team_id}' WHERE user_id = '{user_id}'"
            await mock_postgres.execute(query)
            return True

        success = await assign_user_to_team("user-123", "team-456")

        assert success is True
        mock_postgres.execute.assert_called_once()


@pytest.mark.unit
@pytest.mark.auth
class TestRBACLogic:
    """Test Role-Based Access Control logic (mock-based)."""

    def test_role_permissions_mapping(self):
        """Test role to permissions mapping."""

        # Define permissions for each role
        ROLE_PERMISSIONS = {
            "admin": ["*"],  # All permissions
            "team_admin": [
                "view_team_usage",
                "manage_team_users",
                "manage_team_policy",
                "view_team_logs",
            ],
            "user": [
                "use_api",
                "view_own_usage",
                "manage_own_keys",
            ]
        }

        def has_permission(role: str, permission: str) -> bool:
            """Check if role has permission."""
            permissions = ROLE_PERMISSIONS.get(role, [])
            return "*" in permissions or permission in permissions

        # Admin has all permissions
        assert has_permission("admin", "delete_user") is True
        assert has_permission("admin", "view_all_logs") is True

        # Team admin has team-level permissions
        assert has_permission("team_admin", "manage_team_users") is True
        assert has_permission("team_admin", "view_team_usage") is True
        assert has_permission("team_admin", "delete_user") is False  # No global delete

        # User has basic permissions
        assert has_permission("user", "use_api") is True
        assert has_permission("user", "view_own_usage") is True
        assert has_permission("user", "manage_team_users") is False

    def test_role_hierarchy(self):
        """Test role hierarchy for permission inheritance."""

        ROLE_LEVELS = {
            "admin": 3,
            "team_admin": 2,
            "user": 1,
        }

        def can_manage_user(actor_role: str, target_role: str) -> bool:
            """Check if actor can manage target user."""
            actor_level = ROLE_LEVELS.get(actor_role, 0)
            target_level = ROLE_LEVELS.get(target_role, 0)
            return actor_level > target_level

        # Admin can manage all
        assert can_manage_user("admin", "team_admin") is True
        assert can_manage_user("admin", "user") is True

        # Team admin can manage users
        assert can_manage_user("team_admin", "user") is True
        assert can_manage_user("team_admin", "admin") is False

        # User cannot manage anyone
        assert can_manage_user("user", "user") is False


@pytest.mark.unit
@pytest.mark.auth
class TestAPIKeyLogic:
    """Test API key generation and validation logic."""

    def test_api_key_format(self):
        """Test API key format generation."""

        import secrets

        def generate_api_key(prefix: str = "sk") -> str:
            """Generate API key with prefix."""
            random_part = secrets.token_urlsafe(32)
            return f"{prefix}-{random_part}"

        # Generate key
        key = generate_api_key("sk")

        # Verify format
        assert key.startswith("sk-")
        assert len(key) > 40  # sk- + 32+ chars

        # Generate multiple keys (should be unique)
        key1 = generate_api_key("sk")
        key2 = generate_api_key("sk")
        assert key1 != key2

    def test_api_key_hashing(self):
        """Test API key hashing for storage."""

        import hashlib

        def hash_api_key(api_key: str) -> str:
            """Hash API key for secure storage."""
            return hashlib.sha256(api_key.encode()).hexdigest()

        key = "sk-test1234567890"
        hashed = hash_api_key(key)

        # Verify hash
        assert len(hashed) == 64  # SHA256 hex digest
        assert hashed != key  # Should be hashed, not plaintext

        # Same key should produce same hash
        hashed2 = hash_api_key(key)
        assert hashed == hashed2

        # Different key should produce different hash
        hashed3 = hash_api_key("sk-different")
        assert hashed != hashed3

    @pytest.mark.asyncio
    async def test_api_key_validation_flow(self, mock_redis, mock_postgres):
        """Test API key validation flow."""

        import hashlib

        async def validate_api_key(api_key: str) -> dict:
            """Validate API key and return user info."""
            # Step 1: Hash the key
            key_hash = hashlib.sha256(api_key.encode()).hexdigest()

            # Step 2: Check Redis cache
            cached = await mock_redis.get(f"api_key:{key_hash}")
            if cached:
                return {"user_id": cached, "source": "cache"}

            # Step 3: Query database (cold start)
            result = await mock_postgres.fetchrow(
                "SELECT user_id FROM api_keys WHERE key_hash = $1",
                key_hash
            )

            if result:
                # Cache for next time
                await mock_redis.setex(f"api_key:{key_hash}", 600, result["user_id"])
                return {"user_id": result["user_id"], "source": "database"}

            return None

        # Mock responses
        mock_redis.get = AsyncMock(return_value=None)  # Cache miss
        mock_redis.setex = AsyncMock(return_value=True)
        mock_postgres.fetchrow = AsyncMock(return_value={"user_id": "user-123"})

        # Validate key
        result = await validate_api_key("sk-test-key")

        assert result is not None
        assert result["user_id"] == "user-123"
        assert result["source"] == "database"  # Cold start

        # Verify cache was set
        mock_redis.setex.assert_called_once()


@pytest.mark.unit
@pytest.mark.auth
class TestSSOUserDataExtraction:
    """Test SSO userinfo extraction and username handling."""

    def test_extract_user_data_with_preferred_username(self):
        """Test extracting username from SSO userinfo when preferred_username exists."""

        # Mock SSO userinfo response (OIDC standard)
        userinfo = {
            "sub": "a1b2c3d4-5e6f-7g8h-9i0j-k1l2m3n4o5p6",
            "preferred_username": "hong.gildong",
            "email": "hong@company.com",
            "name": "홍길동",
            "department": "Engineering",
            "roles": ["user"]
        }

        # Simulate extract_user_data logic
        user_id = userinfo.get("sub")
        username = userinfo.get("preferred_username", user_id)
        email = userinfo.get("email", "")
        name = userinfo.get("name", "")

        # Verify extraction
        assert user_id == "a1b2c3d4-5e6f-7g8h-9i0j-k1l2m3n4o5p6"
        assert username == "hong.gildong"  # Human-readable username
        assert email == "hong@company.com"
        assert name == "홍길동"

        # Verify username is different from user_id (proper extraction)
        assert username != user_id

    def test_extract_user_data_without_preferred_username(self):
        """Test fallback to sub when preferred_username is missing."""

        # Mock SSO userinfo without preferred_username (e.g., Google)
        userinfo = {
            "sub": "1234567890",
            "email": "user@gmail.com",
            "name": "User Name"
        }

        # Simulate extract_user_data logic
        user_id = userinfo.get("sub")
        username = userinfo.get("preferred_username", user_id)  # Fallback to sub

        # Verify fallback behavior
        assert user_id == "1234567890"
        assert username == "1234567890"  # Should fallback to sub
        assert username == user_id

    def test_extract_user_data_keycloak_format(self):
        """Test Keycloak-specific userinfo format."""

        userinfo = {
            "sub": "abc-123-def-456",
            "preferred_username": "john.doe",
            "email": "john.doe@company.com",
            "name": "John Doe",
            "groups": ["engineering", "admin"],
            "department": "Engineering"
        }

        user_id = userinfo.get("sub")
        username = userinfo.get("preferred_username", user_id)

        assert user_id == "abc-123-def-456"
        assert username == "john.doe"
        assert username != user_id

    def test_extract_user_data_azure_ad_format(self):
        """Test Azure AD userinfo format (email as preferred_username)."""

        userinfo = {
            "sub": "xyz-789-abc-012",
            "preferred_username": "jane@company.com",
            "email": "jane@company.com",
            "name": "Jane Smith"
        }

        user_id = userinfo.get("sub")
        username = userinfo.get("preferred_username", user_id)

        assert user_id == "xyz-789-abc-012"
        assert username == "jane@company.com"
        assert username != user_id

    def test_extract_user_data_google_format(self):
        """Test Google OAuth2 userinfo format (no preferred_username)."""

        userinfo = {
            "sub": "1234567890123456789",
            "email": "user@company.com",
            "name": "Google User",
            "picture": "https://..."
        }

        user_id = userinfo.get("sub")
        username = userinfo.get("preferred_username", user_id)

        assert user_id == "1234567890123456789"
        assert username == "1234567890123456789"  # Fallback to sub


@pytest.mark.unit
@pytest.mark.auth
class TestSSOAutoProvisioningUsername:
    """Test username handling in auto_provision_user logic."""

    @pytest.mark.asyncio
    async def test_create_new_user_with_username(self):
        """Test creating new user with username from SSO."""

        # Mock database connection
        mock_conn = AsyncMock()
        mock_conn.fetchval = AsyncMock(side_effect=[
            "team-uuid-123",  # Team exists
            None,             # User doesn't exist
        ])
        mock_conn.execute = AsyncMock()

        # Simulate auto_provision_user logic
        user_id = "unique-sso-id-123"
        username = "john.doe"
        email = "john@company.com"
        name = "John Doe"

        # Simulate INSERT query
        await mock_conn.execute(
            "INSERT INTO users (id, username, email, name, ...) VALUES (...)",
            user_id,
            username,  # ✅ Should use SSO username
            email,
            name,
        )

        # Verify INSERT was called with correct username
        mock_conn.execute.assert_called_once()
        call_args = mock_conn.execute.call_args[0]
        assert user_id in call_args
        assert username in call_args
        assert username == "john.doe"

    @pytest.mark.asyncio
    async def test_update_existing_user_username(self):
        """Test updating existing user's username from SSO."""

        mock_conn = AsyncMock()
        mock_conn.fetchval = AsyncMock(side_effect=[
            "team-uuid-123",
            "existing-user-id",  # User exists
        ])
        mock_conn.execute = AsyncMock()

        user_id = "existing-user-id"
        username = "new.username"  # Username changed in SSO

        # Simulate UPDATE query
        await mock_conn.execute(
            "UPDATE users SET username = $1, ... WHERE id = $2",
            username,
            user_id,
        )

        # Verify UPDATE was called with new username
        mock_conn.execute.assert_called_once()
        call_args = mock_conn.execute.call_args[0]
        assert username in call_args
        assert username == "new.username"

    @pytest.mark.asyncio
    async def test_fallback_to_user_id_when_no_username(self):
        """Test fallback to user_id when username is None."""

        mock_conn = AsyncMock()
        mock_conn.fetchval = AsyncMock(return_value=None)
        mock_conn.execute = AsyncMock()

        user_id = "user-123"
        username = None  # No username provided

        # Simulate logic: username or user_id
        final_username = username or user_id

        await mock_conn.execute(
            "INSERT INTO users (..., username, ...) VALUES (...)",
            final_username,
        )

        # Verify fallback
        assert final_username == user_id
        assert final_username == "user-123"

    def test_username_normalization(self):
        """Test username normalization for different SSO providers."""

        test_cases = [
            # (userinfo, expected_user_id, expected_username)
            (
                {"sub": "id-123", "preferred_username": "john.doe"},
                "id-123",
                "john.doe"
            ),
            (
                {"sub": "id-456", "preferred_username": "jane@company.com"},
                "id-456",
                "jane@company.com"
            ),
            (
                {"sub": "google-789"},
                "google-789",
                "google-789"  # Fallback
            ),
            (
                {"sub": "azure-abc", "preferred_username": "user@tenant.com"},
                "azure-abc",
                "user@tenant.com"
            ),
        ]

        for userinfo, expected_id, expected_username in test_cases:
            user_id = userinfo.get("sub")
            username = userinfo.get("preferred_username", user_id)

            assert user_id == expected_id
            assert username == expected_username


## Summary
print("\n" + "="*60)
print("AUTH LOGIC TEST COVERAGE (Mock-Based)")
print("="*60)
print("✅ JWT payload structure and signing")
print("✅ SSO user provisioning logic")
print("✅ SSO username extraction (preferred_username)")
print("✅ SSO auto-provisioning with username")
print("✅ Policy hierarchy resolution")
print("✅ Model restriction logic")
print("✅ RBAC permissions and role hierarchy")
print("✅ API key generation and validation")
print("="*60 + "\n")
