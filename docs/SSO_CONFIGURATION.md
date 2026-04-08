# SSO Configuration Guide

> Complete guide for configuring OpenID Connect (OIDC) authentication

**Last Updated**: 2026-04-08

---

## 📋 Table of Contents

- [Quick Start](#quick-start)
- [Environment Variables](#environment-variables)
- [Provider-Specific Guides](#provider-specific-guides)
- [Advanced Configuration](#advanced-configuration)
- [Troubleshooting](#troubleshooting)

---

## 🚀 Quick Start

### 1. Basic Setup

```bash
# .env
SSO_MOCK=false
AUTH_SERVICE_URL=https://llm-gateway.your-company.com

# OIDC Provider URLs (example: Keycloak)
SSO_AUTHORIZE_URL=https://sso.company.com/auth/realms/company/protocol/openid-connect/auth
SSO_TOKEN_URL=https://sso.company.com/auth/realms/company/protocol/openid-connect/token
SSO_USERINFO_URL=https://sso.company.com/auth/realms/company/protocol/openid-connect/userinfo
SSO_ISSUER=https://sso.company.com/auth/realms/company

# Client Credentials
SSO_CLIENT_ID=llm-gateway
SSO_CLIENT_SECRET=your-secret-here
```

### 2. Redirect URI Registration

Register this callback URL in your SSO provider:

```
https://llm-gateway.your-company.com/auth/callback
```

### 3. Test

```bash
# Start services
docker-compose up -d

# Open browser
https://llm-gateway.your-company.com
```

---

## 🔧 Environment Variables

### Required Variables

| Variable | Description | Example |
|----------|-------------|---------|
| `SSO_MOCK` | Enable/disable mock SSO (dev only) | `false` |
| `AUTH_SERVICE_URL` | Base URL of auth service | `https://llm-gateway.company.com` |
| `SSO_AUTHORIZE_URL` | OIDC authorization endpoint | `https://sso.company.com/authorize` |
| `SSO_TOKEN_URL` | OIDC token endpoint | `https://sso.company.com/token` |
| `SSO_USERINFO_URL` | OIDC userinfo endpoint | `https://sso.company.com/userinfo` |
| `SSO_ISSUER` | OIDC issuer identifier | `https://sso.company.com` |
| `SSO_CLIENT_ID` | OAuth2 client ID | `llm-gateway-prod` |
| `SSO_CLIENT_SECRET` | OAuth2 client secret | `***` |

### Optional Parameters (OIDC Request Customization)

| Variable | Default | Description | Example Values |
|----------|---------|-------------|----------------|
| `SSO_RESPONSE_TYPE` | `code` | OAuth2 response type | `code`, `id_token`, `code id_token` |
| `SSO_SCOPE` | `openid email profile` | OIDC scopes (space-separated) | `openid email profile groups` |
| `SSO_PROMPT` | (none) | Authentication prompt behavior | `none`, `login`, `consent`, `select_account` |
| `SSO_ACCESS_TYPE` | (none) | Access type for refresh tokens | `offline` (Google), `online` |
| `SSO_ADDITIONAL_PARAMS` | (none) | Custom parameters (JSON format) | `{"hd": "company.com"}` |

### Auto-Calculated Properties

These are automatically calculated from `AUTH_SERVICE_URL`:

- **Redirect URI**: `{AUTH_SERVICE_URL}/auth/callback`
- **Logout Redirect URI**: `{AUTH_SERVICE_URL}/auth/logout`

---

## 🏢 Provider-Specific Guides

### Keycloak

```bash
# .env for Keycloak
SSO_MOCK=false
AUTH_SERVICE_URL=https://llm-gateway.your-company.com

SSO_AUTHORIZE_URL=https://keycloak.company.com/auth/realms/company/protocol/openid-connect/auth
SSO_TOKEN_URL=https://keycloak.company.com/auth/realms/company/protocol/openid-connect/token
SSO_USERINFO_URL=https://keycloak.company.com/auth/realms/company/protocol/openid-connect/userinfo
SSO_ISSUER=https://keycloak.company.com/auth/realms/company
SSO_CLIENT_ID=llm-gateway
SSO_CLIENT_SECRET=your-keycloak-secret

# Optional: Request groups in UserInfo
SSO_SCOPE=openid email profile groups
```

**Keycloak Client Configuration**:
1. Client Protocol: `openid-connect`
2. Access Type: `confidential`
3. Valid Redirect URIs: `https://llm-gateway.your-company.com/auth/callback`
4. Standard Flow Enabled: `ON`
5. Direct Access Grants Enabled: `OFF`

**Custom Mappers** (for team/role claims):
- User Attribute → `team`
- User Realm Role → `roles`
- User Attribute → `department`

---

### Okta

```bash
# .env for Okta
SSO_MOCK=false
AUTH_SERVICE_URL=https://llm-gateway.your-company.com

SSO_AUTHORIZE_URL=https://company.okta.com/oauth2/default/v1/authorize
SSO_TOKEN_URL=https://company.okta.com/oauth2/default/v1/token
SSO_USERINFO_URL=https://company.okta.com/oauth2/default/v1/userinfo
SSO_ISSUER=https://company.okta.com/oauth2/default
SSO_CLIENT_ID=your-okta-client-id
SSO_CLIENT_SECRET=your-okta-secret

# Include groups in claims
SSO_SCOPE=openid email profile groups
```

**Okta Application Settings**:
1. Application Type: `Web Application`
2. Grant Type: `Authorization Code`
3. Sign-in redirect URIs: `https://llm-gateway.your-company.com/auth/callback`
4. Assignments: Assign to relevant groups

---

### Google Workspace

```bash
# .env for Google Workspace
SSO_MOCK=false
AUTH_SERVICE_URL=https://llm-gateway.your-company.com

SSO_AUTHORIZE_URL=https://accounts.google.com/o/oauth2/v2/auth
SSO_TOKEN_URL=https://oauth2.googleapis.com/token
SSO_USERINFO_URL=https://openidconnect.googleapis.com/v1/userinfo
SSO_ISSUER=https://accounts.google.com
SSO_CLIENT_ID=your-app.apps.googleusercontent.com
SSO_CLIENT_SECRET=your-google-secret

# Google-specific parameters
SSO_PROMPT=select_account
SSO_ACCESS_TYPE=offline
SSO_ADDITIONAL_PARAMS={"hd": "your-company.com"}
```

**Google Cloud Console Setup**:
1. Create OAuth 2.0 Client ID (Web application)
2. Authorized redirect URIs: `https://llm-gateway.your-company.com/auth/callback`
3. OAuth consent screen: Internal (for Workspace)

**Custom Parameters**:
- `hd`: Restrict to specific hosted domain
- `prompt=select_account`: Force account selection
- `access_type=offline`: Get refresh token

---

### Azure AD / Entra ID

```bash
# .env for Azure AD
SSO_MOCK=false
AUTH_SERVICE_URL=https://llm-gateway.your-company.com

SSO_AUTHORIZE_URL=https://login.microsoftonline.com/{tenant-id}/oauth2/v2.0/authorize
SSO_TOKEN_URL=https://login.microsoftonline.com/{tenant-id}/oauth2/v2.0/token
SSO_USERINFO_URL=https://graph.microsoft.com/oidc/userinfo
SSO_ISSUER=https://login.microsoftonline.com/{tenant-id}/v2.0
SSO_CLIENT_ID=your-application-client-id
SSO_CLIENT_SECRET=your-azure-secret

# Include User.Read for Graph API
SSO_SCOPE=openid email profile User.Read
```

**Azure AD App Registration**:
1. Supported account types: Single tenant
2. Redirect URI (Web): `https://llm-gateway.your-company.com/auth/callback`
3. API permissions: `openid`, `email`, `profile`, `User.Read`
4. Client secret: Create and copy value

---

### Auth0

```bash
# .env for Auth0
SSO_MOCK=false
AUTH_SERVICE_URL=https://llm-gateway.your-company.com

SSO_AUTHORIZE_URL=https://your-tenant.auth0.com/authorize
SSO_TOKEN_URL=https://your-tenant.auth0.com/oauth/token
SSO_USERINFO_URL=https://your-tenant.auth0.com/userinfo
SSO_ISSUER=https://your-tenant.auth0.com/
SSO_CLIENT_ID=your-auth0-client-id
SSO_CLIENT_SECRET=your-auth0-secret
```

---

## 🔬 Advanced Configuration

### Custom Scopes

Request additional scopes from your OIDC provider:

```bash
# Request groups and roles
SSO_SCOPE=openid email profile groups roles

# Request offline access (refresh token)
SSO_SCOPE=openid email profile offline_access
```

### Custom Parameters (JSON)

Add provider-specific parameters:

```bash
# Example: Google Workspace - restrict to domain
SSO_ADDITIONAL_PARAMS={"hd": "company.com"}

# Example: Okta - request specific claims
SSO_ADDITIONAL_PARAMS={"claims": {"id_token": {"groups": {"essential": true}}}}

# Example: Azure AD - prompt for consent
SSO_ADDITIONAL_PARAMS={"prompt": "consent", "domain_hint": "company.com"}
```

### Force Re-authentication

```bash
# Always show login screen
SSO_PROMPT=login

# Always show consent screen
SSO_PROMPT=consent
```

### Refresh Token Support

```bash
# Google/Gmail
SSO_ACCESS_TYPE=offline
SSO_PROMPT=consent  # Required for first-time offline access

# Azure AD
SSO_SCOPE=openid email profile offline_access

# Keycloak
# Enabled by default with Authorization Code flow
```

---

## 🧪 Testing Configuration

### 1. Mock SSO (Development)

```bash
# .env
SSO_MOCK=true
```

- Auto-login as `mock@company.com`
- No external SSO required
- Good for local development

### 2. Real SSO (Staging)

```bash
# .env
SSO_MOCK=false
AUTH_SERVICE_URL=https://llm-gateway-staging.company.com

# Point to staging SSO
SSO_AUTHORIZE_URL=https://sso-staging.company.com/authorize
# ... other URLs
```

### 3. Verify Configuration

```bash
# Start services
docker-compose up -d

# Check logs
docker-compose logs -f auth-service

# Test login flow
curl https://llm-gateway.company.com/auth/sso-redirect
```

Expected logs:
```
INFO: SSO configuration validated
INFO: Redirect URI: https://llm-gateway.company.com/auth/callback
INFO: Scopes: openid email profile
```

---

## 🐛 Troubleshooting

### Error: "SSO not configured"

**Cause**: Missing SSO environment variables

**Fix**:
```bash
# Ensure all required variables are set
SSO_AUTHORIZE_URL=...
SSO_TOKEN_URL=...
SSO_USERINFO_URL=...
SSO_CLIENT_ID=...
SSO_CLIENT_SECRET=...
```

### Error: "Invalid redirect_uri"

**Cause**: Redirect URI mismatch between `.env` and SSO provider

**Fix**:
1. Check `.env`: `AUTH_SERVICE_URL=https://llm-gateway.company.com`
2. Auto-calculated redirect: `{AUTH_SERVICE_URL}/auth/callback`
3. Ensure SSO provider has exact same URI registered

### Error: "Invalid state"

**Cause**: CSRF state token mismatch

**Fix**:
- Redis connection issue (state stored in Redis)
- Check: `docker-compose logs redis`
- Verify: `REDIS_URL` in `.env`

### Error: "Token exchange failed"

**Cause**: Incorrect `SSO_CLIENT_SECRET` or token endpoint

**Fix**:
```bash
# Verify client secret
echo $SSO_CLIENT_SECRET

# Test token endpoint
curl -X POST $SSO_TOKEN_URL \
  -d "grant_type=client_credentials" \
  -d "client_id=$SSO_CLIENT_ID" \
  -d "client_secret=$SSO_CLIENT_SECRET"
```

### Error: "Scopes not granted"

**Cause**: User didn't consent or scopes not configured in provider

**Fix**:
1. Check SSO provider: Ensure scopes are enabled
2. Force consent: `SSO_PROMPT=consent`
3. Check logs: `docker-compose logs auth-service`

---

## 📚 References

### OIDC Specification
- [OpenID Connect Core](https://openid.net/specs/openid-connect-core-1_0.html)
- [OAuth 2.0 RFC 6749](https://tools.ietf.org/html/rfc6749)

### Provider Documentation
- [Keycloak OIDC](https://www.keycloak.org/docs/latest/securing_apps/#_oidc)
- [Okta OIDC](https://developer.okta.com/docs/guides/implement-grant-type/authcode/main/)
- [Google OAuth2](https://developers.google.com/identity/protocols/oauth2)
- [Azure AD OIDC](https://learn.microsoft.com/en-us/azure/active-directory/develop/v2-protocols-oidc)
- [Auth0 OIDC](https://auth0.com/docs/authenticate/protocols/openid-connect-protocol)

---

## ✅ Configuration Checklist

Before going to production:

- [ ] `SSO_MOCK=false`
- [ ] All SSO URLs configured (authorize, token, userinfo)
- [ ] Client ID and secret obtained from provider
- [ ] Redirect URI registered in provider
- [ ] Scopes configured and approved
- [ ] Test login flow end-to-end
- [ ] Verify user claims (email, name, team, role)
- [ ] Test logout flow
- [ ] Monitor logs for errors
- [ ] Document provider-specific settings

---

**Need Help?**
- Check [SSO_SERVICE.md](SSO_SERVICE.md) for architecture details
- See [.env.example](.env.example) for configuration examples
- Review logs: `docker-compose logs -f auth-service`
