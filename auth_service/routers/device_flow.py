"""
OAuth 2.0 Device Authorization Flow
Enables CLI tools to authenticate without browser interaction
"""

from fastapi import APIRouter, HTTPException, Depends, Form
from fastapi.responses import HTMLResponse
import redis.asyncio as aioredis
import secrets
import string
import json
from datetime import datetime
from typing import Dict

from auth_service.config import settings
from auth_service.models.user import UserSession
from auth_service.services.jwt import get_jwt_service
from auth_service.dependencies import get_redis, get_current_user

router = APIRouter(prefix="/device", tags=["device-flow"])


def generate_user_code() -> str:
    """
    Generate user-friendly 8-character code

    Format: ABCD-1234 (4 uppercase letters + 4 digits)
    Easy to type and read
    """
    letters = ''.join(secrets.choice(string.ascii_uppercase) for _ in range(4))
    digits = ''.join(secrets.choice(string.digits) for _ in range(4))
    return f"{letters}-{digits}"


@router.post("/code")
async def request_device_code(
    client_id: str = Form(...),
    redis: aioredis.Redis = Depends(get_redis)
):
    """
    Step 1: CLI requests device code

    Client (Roo Code, Cline, etc.) calls this endpoint to initiate authentication.

    Request:
        POST /device/code
        Content-Type: application/x-www-form-urlencoded

        client_id=roo-code

    Response:
        {
            "device_code": "550e8400-e29b-41d4-a716-446655440000",
            "user_code": "ABCD-1234",
            "verification_uri": "https://auth.company.com/device/verify",
            "verification_uri_complete": "https://auth.company.com/device/verify?user_code=ABCD-1234",
            "expires_in": 300,
            "interval": 5
        }
    """
    # Generate codes
    device_code = secrets.token_urlsafe(32)
    user_code = generate_user_code()

    # Store in Redis with 5-minute expiration
    await redis.setex(
        f"device:{device_code}",
        300,  # 5 minutes
        json.dumps({
            "user_code": user_code,
            "client_id": client_id,
            "status": "pending",
            "created_at": datetime.utcnow().isoformat()
        })
    )

    # Also index by user_code for verification page lookup
    await redis.setex(
        f"device:user_code:{user_code}",
        300,
        device_code
    )

    verification_uri = f"{settings.auth_service_url}/device/verify"
    verification_uri_complete = f"{verification_uri}?user_code={user_code}"

    return {
        "device_code": device_code,
        "user_code": user_code,
        "verification_uri": verification_uri,
        "verification_uri_complete": verification_uri_complete,
        "expires_in": 300,
        "interval": 5  # CLI should poll every 5 seconds
    }


@router.get("/verify", response_class=HTMLResponse)
async def verify_page(
    user_code: str,
    redis: aioredis.Redis = Depends(get_redis)
):
    """
    Step 2: User opens browser to verify device

    User navigates to this page (or scans QR code) and enters user_code.
    This page displays the code and asks for confirmation.

    Query params:
        user_code: The 8-character code displayed in CLI (e.g., "ABCD-1234")
    """
    # Lookup device_code by user_code
    device_code = await redis.get(f"device:user_code:{user_code}")
    if not device_code:
        return HTMLResponse(
            content="""
            <!DOCTYPE html>
            <html>
            <head>
                <title>Invalid Code</title>
                <style>
                    body { font-family: Arial; text-align: center; padding: 50px; background: #f5f5f5; }
                    .error { color: #dc3545; font-size: 24px; }
                </style>
            </head>
            <body>
                <div class="error">❌ Invalid or Expired Code</div>
                <p>The code you entered is invalid or has expired.</p>
                <p>Please check your CLI tool and try again.</p>
            </body>
            </html>
            """,
            status_code=404
        )

    device_code_str = device_code.decode() if isinstance(device_code, bytes) else device_code
    device_data = await redis.get(f"device:{device_code_str}")

    if not device_data:
        return HTMLResponse(
            content="""
            <!DOCTYPE html>
            <html>
            <head>
                <title>Expired Code</title>
                <style>
                    body { font-family: Arial; text-align: center; padding: 50px; background: #f5f5f5; }
                    .error { color: #dc3545; font-size: 24px; }
                </style>
            </head>
            <body>
                <div class="error">⏰ Code Expired</div>
                <p>This code has expired. Please request a new code from your CLI tool.</p>
            </body>
            </html>
            """,
            status_code=410
        )

    device_info = json.loads(device_data)

    return HTMLResponse(f"""
        <!DOCTYPE html>
        <html>
        <head>
            <title>Device Authentication</title>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <style>
                * {{ margin: 0; padding: 0; box-sizing: border-box; }}
                body {{
                    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
                    background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                    min-height: 100vh;
                    display: flex;
                    align-items: center;
                    justify-content: center;
                    padding: 20px;
                }}
                .container {{
                    background: white;
                    border-radius: 16px;
                    box-shadow: 0 20px 60px rgba(0,0,0,0.3);
                    padding: 40px;
                    max-width: 500px;
                    width: 100%;
                }}
                h1 {{
                    font-size: 28px;
                    color: #333;
                    margin-bottom: 10px;
                    text-align: center;
                }}
                .subtitle {{
                    color: #666;
                    text-align: center;
                    margin-bottom: 30px;
                }}
                .code-display {{
                    background: #f8f9fa;
                    border: 3px dashed #667eea;
                    border-radius: 12px;
                    padding: 30px;
                    text-align: center;
                    margin: 30px 0;
                }}
                .code {{
                    font-size: 48px;
                    font-weight: bold;
                    color: #667eea;
                    letter-spacing: 8px;
                    font-family: "Courier New", monospace;
                }}
                .client-info {{
                    background: #e7f3ff;
                    border-left: 4px solid #007bff;
                    padding: 15px;
                    margin: 20px 0;
                    border-radius: 4px;
                }}
                .client-info strong {{
                    color: #007bff;
                }}
                .warning {{
                    background: #fff3cd;
                    border-left: 4px solid #ffc107;
                    padding: 15px;
                    margin: 20px 0;
                    border-radius: 4px;
                    font-size: 14px;
                    color: #856404;
                }}
                .button-group {{
                    display: flex;
                    gap: 15px;
                    margin-top: 30px;
                }}
                button {{
                    flex: 1;
                    padding: 15px 30px;
                    font-size: 16px;
                    font-weight: 600;
                    border: none;
                    border-radius: 8px;
                    cursor: pointer;
                    transition: all 0.3s ease;
                }}
                .approve {{
                    background: #28a745;
                    color: white;
                }}
                .approve:hover {{
                    background: #218838;
                    transform: translateY(-2px);
                    box-shadow: 0 4px 12px rgba(40, 167, 69, 0.3);
                }}
                .deny {{
                    background: #dc3545;
                    color: white;
                }}
                .deny:hover {{
                    background: #c82333;
                    transform: translateY(-2px);
                    box-shadow: 0 4px 12px rgba(220, 53, 69, 0.3);
                }}
            </style>
        </head>
        <body>
            <div class="container">
                <h1>🔐 Device Authentication</h1>
                <p class="subtitle">Confirm this code matches your CLI tool</p>

                <div class="code-display">
                    <div class="code">{user_code}</div>
                </div>

                <div class="client-info">
                    <strong>Client:</strong> {device_info.get('client_id', 'Unknown')}
                </div>

                <div class="warning">
                    <strong>⚠️ Security Warning:</strong><br>
                    Only approve if you initiated this authentication from your CLI tool.
                    This will grant API access to the requesting device.
                </div>

                <form method="POST" action="/device/approve">
                    <input type="hidden" name="user_code" value="{user_code}">
                    <div class="button-group">
                        <button type="submit" class="approve">✅ Approve</button>
                        <button type="button" class="deny" onclick="window.close()">❌ Deny</button>
                    </div>
                </form>
            </div>
        </body>
        </html>
    """)


@router.post("/approve")
async def approve_device(
    user_code: str = Form(...),
    user: UserSession = Depends(get_current_user),
    redis: aioredis.Redis = Depends(get_redis)
):
    """
    Step 3: User approves device authentication

    User clicks "Approve" button after SSO login.
    This endpoint generates JWT token and updates device status.

    Form data:
        user_code: The 8-character code
    """
    # Lookup device_code by user_code
    device_code = await redis.get(f"device:user_code:{user_code}")
    if not device_code:
        raise HTTPException(status_code=404, detail="Invalid or expired user code")

    device_code_str = device_code.decode() if isinstance(device_code, bytes) else device_code
    device_data = await redis.get(f"device:{device_code_str}")

    if not device_data:
        raise HTTPException(status_code=410, detail="Device code expired")

    # Generate JWT token
    jwt_service = get_jwt_service()
    access_token = jwt_service.create_token(
        user_id=user.user_id,
        email=user.email,
        role=user.role,
        exp_minutes=60  # 1 hour
    )

    # Update device status in Redis
    await redis.set(
        f"device:{device_code_str}",
        json.dumps({
            "status": "approved",
            "access_token": access_token,
            "token_type": "Bearer",
            "expires_in": 3600,
            "user_id": user.user_id,
            "email": user.email
        }),
        ex=300  # Keep for 5 minutes for CLI to poll
    )

    return HTMLResponse("""
        <!DOCTYPE html>
        <html>
        <head>
            <title>Approved</title>
            <meta charset="UTF-8">
            <style>
                * { margin: 0; padding: 0; box-sizing: border-box; }
                body {
                    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
                    background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                    min-height: 100vh;
                    display: flex;
                    align-items: center;
                    justify-content: center;
                }
                .container {
                    background: white;
                    border-radius: 16px;
                    padding: 60px 40px;
                    text-align: center;
                    box-shadow: 0 20px 60px rgba(0,0,0,0.3);
                    max-width: 500px;
                }
                .success-icon {
                    font-size: 80px;
                    margin-bottom: 20px;
                }
                h1 {
                    font-size: 32px;
                    color: #28a745;
                    margin-bottom: 15px;
                }
                p {
                    color: #666;
                    font-size: 18px;
                    line-height: 1.6;
                }
                .close-note {
                    margin-top: 30px;
                    font-size: 14px;
                    color: #999;
                }
            </style>
        </head>
        <body>
            <div class="container">
                <div class="success-icon">✅</div>
                <h1>Authentication Approved!</h1>
                <p>Your CLI tool has been authenticated successfully.</p>
                <p>You can now return to your terminal.</p>
                <p class="close-note">This window will close automatically in 3 seconds...</p>
            </div>
            <script>
                setTimeout(() => {
                    window.close();
                    // If window.close() doesn't work (some browsers block it)
                    document.body.innerHTML = '<div style="text-align:center;padding:50px;">✅ You can safely close this window now.</div>';
                }, 3000);
            </script>
        </body>
        </html>
    """)


@router.post("/token")
async def poll_token(
    device_code: str = Form(...),
    grant_type: str = Form("urn:ietf:params:oauth:grant-type:device_code"),
    redis: aioredis.Redis = Depends(get_redis)
):
    """
    Step 4: CLI polls for token

    Client polls this endpoint every 5 seconds until user approves.

    Request:
        POST /device/token
        Content-Type: application/x-www-form-urlencoded

        grant_type=urn:ietf:params:oauth:grant-type:device_code
        device_code=550e8400-e29b-41d4-a716-446655440000

    Response (pending):
        HTTP 400
        {
            "error": "authorization_pending",
            "error_description": "User has not yet approved the request"
        }

    Response (approved):
        HTTP 200
        {
            "access_token": "eyJhbGciOiJSUzI1NiIs...",
            "token_type": "Bearer",
            "expires_in": 3600
        }

    Response (expired):
        HTTP 400
        {
            "error": "expired_token",
            "error_description": "Device code expired"
        }
    """
    data = await redis.get(f"device:{device_code}")

    if not data:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "expired_token",
                "error_description": "Device code has expired. Please request a new one."
            }
        )

    device_info = json.loads(data)

    if device_info["status"] == "pending":
        raise HTTPException(
            status_code=400,
            detail={
                "error": "authorization_pending",
                "error_description": "User has not yet approved the request. Keep polling."
            }
        )

    # Approved!
    return {
        "access_token": device_info["access_token"],
        "token_type": device_info["token_type"],
        "expires_in": device_info["expires_in"]
    }
