#!/usr/bin/env python3
"""
Auth Service - SSO Authentication & Web UI

Features:
- SSO Authentication (OIDC/SAML support)
- Session Management (Redis)
- API Key Management (via LiteLLM API)
- User Dashboard
- Admin Panel (Rate Limit configuration)

Based on CodeMate Auth Service architecture
Modularized implementation with proper separation of concerns
"""

import os
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from auth_service.routers import (
    auth_router,
    dashboard_router,
    keys_router,
    admin_router,
    jwks_router,
    models_admin_router,
    admin_dashboard_router,
)
from auth_service.config import settings

# Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("auth_service")

# FastAPI App
app = FastAPI(
    title="Enterprise LLM Gateway - Auth Service",
    version="2.0.0",
    description="SSO Authentication and API Key Management for Enterprise LLM Gateway",
)

# CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.auth_service_url],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routers
app.include_router(jwks_router)            # /.well-known/jwks.json (public, no prefix)
app.include_router(dashboard_router)       # Root routes (/, /dashboard, /health)
app.include_router(auth_router)            # /auth/* routes
app.include_router(keys_router)            # /keys/* routes
app.include_router(admin_router)           # /admin/* routes
app.include_router(models_admin_router)    # /api/v1/admin/models/* (REST API)
app.include_router(admin_dashboard_router) # /admin/dashboard/* (UI pages)

# Startup event
@app.on_event("startup")
async def startup_event():
    logger.info("=" * 60)
    logger.info("Auth Service starting up")
    logger.info(f"Environment: {settings.environment}")
    logger.info(f"SSO Mock Mode: {settings.sso_mock}")
    logger.info(f"Redis URL: {settings.redis_url}")
    logger.info(f"PostgreSQL: {settings.postgres_host}:{settings.postgres_port}/{settings.postgres_db}")
    logger.info(f"Auth Service URL: {settings.auth_service_url}")
    logger.info("=" * 60)

    # Initialize PostgreSQL connection
    from auth_service.services.database_client import db_client
    await db_client.initialize()
    logger.info("PostgreSQL connection pool initialized")

# Shutdown event
@app.on_event("shutdown")
async def shutdown_event():
    logger.info("Auth Service shutting down")

    # Close PostgreSQL connection
    from auth_service.services.database_client import db_client
    await db_client.close()
    logger.info("PostgreSQL connection closed")

    # Close Redis connection if needed
    from auth_service.utils import RedisClient
    if RedisClient._instance:
        await RedisClient._instance.close()
        logger.info("Redis connection closed")

# Run
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "auth_service.app:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8000")),
        log_level="info",
        reload=settings.environment == "dev",
    )
