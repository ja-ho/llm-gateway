"""JWKS (JSON Web Key Set) endpoint for JWT verification"""

import json
import logging
import os
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

router = APIRouter(tags=["jwks"])


@router.get("/.well-known/jwks.json")
async def get_jwks():
    """
    JWKS endpoint for JWT verification

    Returns public keys in JWKS format for the LLM Proxy to verify JWTs.
    This endpoint should be publicly accessible (no authentication required).
    """
    jwks_path = os.getenv("JWT_JWKS_FILE_PATH", "keys/jwks.json")

    try:
        with open(jwks_path, "r") as f:
            jwks = json.load(f)

        logger.debug(f"Served JWKS with {len(jwks.get('keys', []))} keys")
        return JSONResponse(content=jwks)

    except FileNotFoundError:
        logger.error(f"JWKS file not found at {jwks_path}")
        raise HTTPException(
            status_code=500,
            detail="JWKS not configured. Please generate JWT keys first."
        )
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JWKS JSON: {e}")
        raise HTTPException(status_code=500, detail="Invalid JWKS format")


@router.get("/health")
async def health_check():
    """Health check for SSO service"""
    return {"status": "healthy", "service": "llm-gateway-sso"}
