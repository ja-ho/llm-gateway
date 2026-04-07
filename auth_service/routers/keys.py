"""API key management routes"""

import logging
from fastapi import APIRouter, Request, HTTPException, Depends, Form, status
from fastapi.responses import HTMLResponse, JSONResponse

from auth_service.models import UserSession
from auth_service.services import LiteLLMClient
from auth_service.dependencies import get_litellm_client, get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/keys", tags=["keys"])


@router.get("")
async def keys_page(
    request: Request,
    user: UserSession = Depends(get_current_user),
    litellm_client: LiteLLMClient = Depends(get_litellm_client),
):
    """API keys management page"""
    try:
        keys = await litellm_client.list_keys(user.user_id)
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
    litellm_client: LiteLLMClient = Depends(get_litellm_client),
):
    """Create a new API key"""
    try:
        result = await litellm_client.generate_key(user.user_id, alias)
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
    Get current JWT token for API access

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
