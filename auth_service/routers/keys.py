"""API key management routes"""

import logging
from fastapi import APIRouter, Request, HTTPException, Depends, Form, status, Query
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from auth_service.models import UserSession
from auth_service.services import SessionService
from auth_service.services.database_client import DatabaseClient
from auth_service.dependencies import get_database_client, get_current_user, get_session_service, get_session_cookie
from auth_service.jwt_generator import get_jwt_generator
from database import db_manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/keys", tags=["keys"])


@router.get("")
async def keys_page(
    request: Request,
    user: UserSession = Depends(get_current_user),
    db_client: DatabaseClient = Depends(get_database_client),
):
    """API keys management page"""
    try:
        keys = await db_client.list_keys(user.user_id)
    except Exception:
        keys = []

    keys_html = ""
    if keys:
        keys_html = "<ul>"
        for key in keys:
            alias = key.get("key_alias", "N/A")
            expires = key.get("expires", "Never")
            keys_html += f"<li>{alias} - Expires: {expires}</li>"
        keys_html += "</ul>"
    else:
        keys_html = "<p>No API keys found.</p>"

    return HTMLResponse(f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>API Keys - Enterprise LLM Gateway</title>
        <style>
            body {{ font-family: Arial, sans-serif; padding: 20px; }}
            .btn {{ padding: 10px 20px; background: #007bff; color: white; text-decoration: none; border-radius: 5px; display: inline-block; margin: 5px; }}
        </style>
    </head>
    <body>
        <h1>🔑 API Keys</h1>
        <p>User: {user.email}</p>

        <h2>Your Keys</h2>
        {keys_html}

        <h2>Create New Key</h2>
        <form action="/keys/create" method="POST">
            <input type="text" name="alias" placeholder="Key alias" required>
            <button type="submit" class="btn">Create Key</button>
        </form>

        <br>
        <a href="/dashboard" class="btn">Back to Dashboard</a>
    </body>
    </html>
    """)


@router.post("/create")
async def create_key(
    request: Request,
    alias: str = Form(...),
    user: UserSession = Depends(get_current_user),
    db_client: DatabaseClient = Depends(get_database_client),
):
    """Create a new API key"""
    try:
        result = await db_client.generate_key(user.user_id, alias)
        key = result.get("key", "")

        return HTMLResponse(f"""
        <!DOCTYPE html>
        <html>
        <head>
            <title>Key Created</title>
            <style>
                body {{ font-family: Arial, sans-serif; padding: 20px; }}
                .key {{ background: #f8f9fa; padding: 20px; border: 2px solid #28a745; border-radius: 5px; margin: 20px 0; }}
                .warning {{ color: #dc3545; font-weight: bold; }}
                .btn {{ padding: 10px 20px; background: #007bff; color: white; text-decoration: none; border-radius: 5px; display: inline-block; margin: 5px; }}
            </style>
        </head>
        <body>
            <h1>✅ API Key Created</h1>

            <div class="key">
                <h2>Your API Key:</h2>
                <code>{key}</code>
                <p class="warning">⚠️ Save this key now! It will not be shown again.</p>
            </div>

            <a href="/keys" class="btn">Back to Keys</a>
        </body>
        </html>
        """)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create key: {str(e)}")


@router.get("/jwt-token")
async def get_jwt_token(
    user: UserSession = Depends(get_current_user),
):
    """
    Get current JWT token for API access (JSON)

    Returns the enriched JWT from session (includes team_id, role, allowed_models)
    This JWT can be used directly with the LLM Proxy without additional DB lookups.
    """
    # Get JWT from session (added during SSO login)
    jwt_token = getattr(user, 'jwt', None)

    if not jwt_token:
        raise HTTPException(
            status_code=400,
            detail="No JWT token available in session. Please log out and log in again to get an enriched JWT."
        )

    return JSONResponse({
        "jwt": jwt_token,
        "user_id": user.user_id,
        "email": user.email,
        "team_name": getattr(user, 'team_name', None),
        "role": user.role,
        "usage_example": f"curl -X POST http://localhost:4000/v1/chat/completions -H 'Authorization: Bearer {jwt_token[:50]}...' -H 'Content-Type: application/json' -d '{{...}}'"
    })


@router.get("/jwt-token-ui")
async def get_jwt_token_ui(
    user: UserSession = Depends(get_current_user),
):
    """JWT token management UI page"""
    # Get JWT from session
    jwt_token = getattr(user, 'jwt', None)

    if not jwt_token:
        return HTMLResponse(f"""
        <!DOCTYPE html>
        <html>
        <head>
            <title>JWT Token - Enterprise LLM Gateway</title>
            <style>
                body {{ font-family: Arial, sans-serif; padding: 20px; background: #f5f5f5; }}
                .container {{ max-width: 800px; margin: 0 auto; background: white; padding: 30px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }}
                .btn {{ padding: 10px 20px; background: #007bff; color: white; text-decoration: none; border-radius: 5px; display: inline-block; margin: 5px; border: none; cursor: pointer; }}
                .btn:hover {{ background: #0056b3; }}
                .btn-danger {{ background: #dc3545; }}
                .btn-danger:hover {{ background: #c82333; }}
                .alert {{ background: #f8d7da; color: #721c24; padding: 15px; border-radius: 5px; margin: 20px 0; }}
            </style>
        </head>
        <body>
            <div class="container">
                <h1>🔑 JWT Token</h1>
                <div class="alert">
                    ⚠️ No JWT token available in your session. Please log out and log in again.
                </div>
                <a href="/auth/logout" class="btn btn-danger">Logout and Re-login</a>
                <a href="/dashboard" class="btn">Back to Dashboard</a>
            </div>
        </body>
        </html>
        """)

    # Decode JWT to show expiry info (without verification)
    import jwt as pyjwt
    try:
        decoded = pyjwt.decode(jwt_token, options={"verify_signature": False})
        exp_timestamp = decoded.get('exp', 0)
        iat_timestamp = decoded.get('iat', 0)

        from datetime import datetime
        if exp_timestamp:
            exp_date = datetime.fromtimestamp(exp_timestamp).strftime('%Y-%m-%d %H:%M:%S UTC')
            remaining_hours = (exp_timestamp - datetime.now().timestamp()) / 3600
            remaining_text = f"{remaining_hours:.1f} hours" if remaining_hours > 0 else "Expired"
        else:
            exp_date = "N/A"
            remaining_text = "N/A"

        if iat_timestamp:
            iat_date = datetime.fromtimestamp(iat_timestamp).strftime('%Y-%m-%d %H:%M:%S UTC')
        else:
            iat_date = "N/A"
    except:
        exp_date = "N/A"
        iat_date = "N/A"
        remaining_text = "N/A"

    return HTMLResponse(f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>JWT Token - Enterprise LLM Gateway</title>
        <meta charset="UTF-8">
        <style>
            body {{ font-family: Arial, sans-serif; padding: 20px; background: #f5f5f5; }}
            .container {{ max-width: 900px; margin: 0 auto; background: white; padding: 30px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }}
            .header {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; padding: 20px; margin: -30px -30px 30px -30px; border-radius: 8px 8px 0 0; }}
            .info-card {{ background: #f8f9fa; padding: 20px; border-radius: 5px; margin: 20px 0; }}
            .info-row {{ display: flex; justify-content: space-between; padding: 10px 0; border-bottom: 1px solid #dee2e6; }}
            .info-row:last-child {{ border-bottom: none; }}
            .label {{ font-weight: bold; color: #495057; }}
            .value {{ color: #212529; }}
            .token-box {{ background: #1e1e1e; color: #d4d4d4; padding: 20px; border-radius: 5px; margin: 20px 0; overflow-x: auto; position: relative; }}
            .token-text {{ font-family: 'Courier New', monospace; word-break: break-all; font-size: 12px; line-height: 1.6; }}
            .btn {{ padding: 10px 20px; background: #007bff; color: white; text-decoration: none; border-radius: 5px; display: inline-block; margin: 5px; border: none; cursor: pointer; font-size: 14px; }}
            .btn:hover {{ background: #0056b3; }}
            .btn-success {{ background: #28a745; }}
            .btn-success:hover {{ background: #218838; }}
            .btn-secondary {{ background: #6c757d; }}
            .btn-secondary:hover {{ background: #5a6268; }}
            .btn-warning {{ background: #ffc107; color: #212529; }}
            .btn-warning:hover {{ background: #e0a800; }}
            .copy-btn {{ position: absolute; top: 10px; right: 10px; }}
            .warning {{ background: #fff3cd; color: #856404; padding: 15px; border-radius: 5px; margin: 20px 0; border-left: 4px solid #ffc107; }}
            .success {{ background: #d4edda; color: #155724; padding: 15px; border-radius: 5px; margin: 20px 0; border-left: 4px solid #28a745; }}
            .code-example {{ background: #f8f9fa; padding: 15px; border-left: 4px solid #007bff; margin: 20px 0; }}
            .code-example code {{ font-family: 'Courier New', monospace; display: block; white-space: pre-wrap; word-break: break-all; }}
        </style>
        <script>
            function copyToken() {{
                const tokenText = document.getElementById('token-text').innerText;
                navigator.clipboard.writeText(tokenText).then(() => {{
                    const btn = document.getElementById('copy-btn');
                    btn.textContent = '✓ Copied!';
                    btn.style.background = '#28a745';
                    setTimeout(() => {{
                        btn.textContent = '📋 Copy Token';
                        btn.style.background = '#007bff';
                    }}, 2000);
                }});
            }}

            function refreshToken(hours) {{
                if (confirm('Generate new token with ' + hours + ' hour(s) expiry?')) {{
                    window.location.href = '/keys/refresh-jwt?expiry_hours=' + hours;
                }}
            }}
        </script>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>🔑 JWT Token Management</h1>
                <p>User: {user.email} | Role: {user.role}</p>
            </div>

            <div class="info-card">
                <h2>📊 Token Information</h2>
                <div class="info-row">
                    <span class="label">User ID:</span>
                    <span class="value">{user.user_id}</span>
                </div>
                <div class="info-row">
                    <span class="label">Team:</span>
                    <span class="value">{getattr(user, 'team_name', 'N/A')}</span>
                </div>
                <div class="info-row">
                    <span class="label">Role:</span>
                    <span class="value">{user.role}</span>
                </div>
                <div class="info-row">
                    <span class="label">Issued At:</span>
                    <span class="value">{iat_date}</span>
                </div>
                <div class="info-row">
                    <span class="label">Expires At:</span>
                    <span class="value">{exp_date}</span>
                </div>
                <div class="info-row">
                    <span class="label">Time Remaining:</span>
                    <span class="value" style="color: {'#dc3545' if 'Expired' in remaining_text else '#28a745'}; font-weight: bold;">{remaining_text}</span>
                </div>
            </div>

            <div class="warning">
                ⚠️ <strong>Security Warning:</strong> Keep your JWT token secret! Anyone with this token can make API requests as you.
            </div>

            <h2>🎫 Your JWT Token</h2>
            <div class="token-box">
                <button id="copy-btn" class="btn btn-success copy-btn" onclick="copyToken()">📋 Copy Token</button>
                <div class="token-text" id="token-text">{jwt_token}</div>
            </div>

            <h2>🔄 Refresh Token</h2>
            <p>Generate a new token with custom expiry period:</p>
            <button class="btn" onclick="refreshToken(1)">1 Hour</button>
            <button class="btn" onclick="refreshToken(8)">8 Hours</button>
            <button class="btn btn-success" onclick="refreshToken(24)">24 Hours (Default)</button>
            <button class="btn btn-warning" onclick="refreshToken(168)">7 Days</button>
            <button class="btn btn-secondary" onclick="refreshToken(720)">30 Days</button>

            <h2>💻 Usage Example</h2>
            <div class="code-example">
                <code>curl -X POST http://localhost:4000/v1/chat/completions \\
  -H "Authorization: Bearer {jwt_token[:50]}..." \\
  -H "Content-Type: application/json" \\
  -d '{{
    "model": "claude-3-5-sonnet-20241022",
    "messages": [{{"role": "user", "content": "Hello!"}}]
  }}'</code>
            </div>

            <div style="margin-top: 30px;">
                <a href="/dashboard" class="btn">← Back to Dashboard</a>
                <a href="/keys/jwt-token" class="btn btn-secondary">Get JSON (API)</a>
            </div>
        </div>
    </body>
    </html>
    """)


@router.get("/refresh-jwt")
async def refresh_jwt_token(
    request: Request,
    expiry_hours: int = Query(24, ge=1, le=8760, description="Token expiry in hours (1-8760)"),
    user: UserSession = Depends(get_current_user),
    session_service: SessionService = Depends(get_session_service),
):
    """
    Refresh JWT token with custom expiry period

    Args:
        expiry_hours: Custom expiry in hours (1-8760, default: 24)
                     - 1h: High security (admin recommended)
                     - 8h: Standard user
                     - 24h: Default
                     - 168h (7 days): Extended access
                     - 720h (30 days): Automation/bots
                     - 8760h (1 year): Maximum (not recommended)
    """
    try:
        # Fetch fresh user info from database
        db_user = await db_manager.get_user_policy(user.user_id)

        # Generate new JWT with custom expiry
        jwt_gen = get_jwt_generator()
        new_jwt = jwt_gen.generate_token(
            user_id=user.user_id,
            email=user.email,
            name=user.name,
            team_id=str(db_user.get("team_id")) if db_user.get("team_id") else None,
            team_name=db_user.get("team_name"),
            role=db_user.get("role", "user"),
            allowed_models=db_user.get("allowed_models"),
            expiry_hours=expiry_hours  # Custom expiry!
        )

        # Update session with new JWT
        session_id = get_session_cookie(request)
        if session_id:
            session_data = await session_service.get_session(session_id)
            if session_data:
                session_data['jwt'] = new_jwt
                # Update session in Redis
                await session_service.redis.setex(
                    f"session:{session_id}",
                    session_service.ttl,
                    session_service.serialize(session_data)
                )

        logger.info(f"JWT refreshed for user={user.user_id}, expiry_hours={expiry_hours}")

        # Redirect back to JWT token UI
        return RedirectResponse(url="/keys/jwt-token-ui", status_code=status.HTTP_303_SEE_OTHER)

    except Exception as e:
        logger.error(f"Failed to refresh JWT: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to refresh token: {str(e)}"
        )
