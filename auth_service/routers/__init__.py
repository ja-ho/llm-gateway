"""API routers"""

from auth_service.routers.auth import router as auth_router
from auth_service.routers.dashboard import router as dashboard_router
from auth_service.routers.keys import router as keys_router
from auth_service.routers.admin import router as admin_router
from auth_service.routers.device_flow import router as device_flow_router
from auth_service.routers.jwks import router as jwks_router

__all__ = [
    "auth_router",
    "dashboard_router",
    "keys_router",
    "admin_router",
    "device_flow_router",
    "jwks_router",
]
