"""
Model Management REST API

API-first architecture for admin dashboard (SPA-ready).
Provides CRUD operations for LLM models with automatic config rebuild.
"""

import logging
from typing import List, Optional
from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException, Depends, status

from auth_service.models import UserSession
from auth_service.dependencies import require_admin
from database import db_manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/admin/models", tags=["models-api"])


# ============================================================================
# Pydantic Models (Request/Response Schemas)
# ============================================================================

class ModelResponse(BaseModel):
    """Model response schema"""
    id: int
    model_name: str
    provider: str
    litellm_model: str
    api_base: Optional[str] = None
    api_key_env: Optional[str] = None
    api_key_required: bool
    max_tokens: int
    max_output_tokens: Optional[int] = None
    input_cost_per_token: float
    output_cost_per_token: float
    supports_function_calling: bool
    supports_vision: bool
    supports_streaming: bool
    is_active: bool
    description: Optional[str] = None
    tags: Optional[List[str]] = None

    class Config:
        from_attributes = True


class ModelCreateRequest(BaseModel):
    """Model creation request schema"""
    model_name: str = Field(..., min_length=1, max_length=100, description="Model name (e.g., gpt-4o)")
    provider: str = Field(..., min_length=1, max_length=50, description="Provider (e.g., openai)")
    litellm_model: str = Field(..., min_length=1, max_length=100, description="LiteLLM model ID")
    api_base: Optional[str] = Field(None, description="API base URL")
    api_key_env: Optional[str] = Field(None, description="Environment variable for API key")
    api_key_required: bool = Field(default=True, description="Whether API key is required")
    max_tokens: int = Field(default=128000, ge=1, description="Maximum context tokens")
    max_output_tokens: Optional[int] = Field(None, ge=1, description="Maximum output tokens")
    input_cost_per_token: float = Field(default=0.0, ge=0, description="Input cost in USD per token")
    output_cost_per_token: float = Field(default=0.0, ge=0, description="Output cost in USD per token")
    supports_function_calling: bool = Field(default=False, description="Function calling support")
    supports_vision: bool = Field(default=False, description="Vision/image support")
    supports_streaming: bool = Field(default=True, description="Streaming support")
    is_active: bool = Field(default=True, description="Whether model is active")
    description: Optional[str] = Field(None, description="Model description")
    tags: Optional[List[str]] = Field(None, description="Model tags")


class ModelUpdateRequest(BaseModel):
    """Model update request schema (all fields optional)"""
    model_name: Optional[str] = Field(None, min_length=1, max_length=100)
    provider: Optional[str] = Field(None, min_length=1, max_length=50)
    litellm_model: Optional[str] = Field(None, min_length=1, max_length=100)
    api_base: Optional[str] = None
    api_key_env: Optional[str] = None
    api_key_required: Optional[bool] = None
    max_tokens: Optional[int] = Field(None, ge=1)
    max_output_tokens: Optional[int] = Field(None, ge=1)
    input_cost_per_token: Optional[float] = Field(None, ge=0)
    output_cost_per_token: Optional[float] = Field(None, ge=0)
    supports_function_calling: Optional[bool] = None
    supports_vision: Optional[bool] = None
    supports_streaming: Optional[bool] = None
    is_active: Optional[bool] = None
    description: Optional[str] = None
    tags: Optional[List[str]] = None


class ModelIdResponse(BaseModel):
    """Response after creating model"""
    model_id: int
    message: str


class MessageResponse(BaseModel):
    """Generic message response"""
    message: str


# ============================================================================
# REST API Endpoints
# ============================================================================

@router.get("", response_model=List[ModelResponse])
async def list_models(user: UserSession = Depends(require_admin)):
    """
    Get all LLM models (admin only).

    Returns list of all models with full details.
    """
    try:
        if not db_manager.pool:
            await db_manager.initialize()

        models = await db_manager.get_all_models()

        # Parse tags from JSON string to list
        import json
        for model in models:
            if model.get('tags') and isinstance(model['tags'], str):
                try:
                    model['tags'] = json.loads(model['tags'])
                except json.JSONDecodeError:
                    model['tags'] = []
            elif not model.get('tags'):
                model['tags'] = []

        return models

    except Exception as e:
        logger.error(f"Error listing models: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to retrieve models: {str(e)}"
        )


@router.get("/{model_id}", response_model=ModelResponse)
async def get_model(
    model_id: int,
    user: UserSession = Depends(require_admin)
):
    """
    Get single model by ID (admin only).

    Args:
        model_id: Model ID

    Returns:
        Model details
    """
    try:
        if not db_manager.pool:
            await db_manager.initialize()

        model = await db_manager.get_model_by_id(model_id)

        if not model:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Model {model_id} not found"
            )

        return model

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting model {model_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to retrieve model: {str(e)}"
        )


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ModelIdResponse)
async def create_model(
    model_data: ModelCreateRequest,
    user: UserSession = Depends(require_admin)
):
    """
    Create new LLM model (admin only).

    Args:
        model_data: Model creation data

    Returns:
        Created model ID
    """
    try:
        if not db_manager.pool:
            await db_manager.initialize()

        # Create model
        model_id = await db_manager.create_model(
            model_name=model_data.model_name,
            provider=model_data.provider,
            litellm_model=model_data.litellm_model,
            api_base=model_data.api_base,
            api_key_env=model_data.api_key_env,
            api_key_required=model_data.api_key_required,
            max_tokens=model_data.max_tokens,
            max_output_tokens=model_data.max_output_tokens,
            input_cost_per_token=model_data.input_cost_per_token,
            output_cost_per_token=model_data.output_cost_per_token,
            supports_function_calling=model_data.supports_function_calling,
            supports_vision=model_data.supports_vision,
            supports_streaming=model_data.supports_streaming,
            is_active=model_data.is_active,
            description=model_data.description,
            tags=model_data.tags
        )

        if not model_id:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to create model"
            )

        # Trigger config rebuild
        await db_manager.trigger_config_rebuild()

        logger.info(f"Model created by {user.user_id}: {model_data.model_name} (ID: {model_id})")

        return {
            "model_id": model_id,
            "message": f"Model '{model_data.model_name}' created successfully. Config rebuild triggered."
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating model: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create model: {str(e)}"
        )


@router.put("/{model_id}", response_model=MessageResponse)
async def update_model(
    model_id: int,
    model_data: ModelUpdateRequest,
    user: UserSession = Depends(require_admin)
):
    """
    Update existing model (admin only).

    Only provided fields will be updated.

    Args:
        model_id: Model ID to update
        model_data: Fields to update

    Returns:
        Success message
    """
    try:
        if not db_manager.pool:
            await db_manager.initialize()

        # Update model
        success = await db_manager.update_model(
            model_id=model_id,
            model_name=model_data.model_name,
            provider=model_data.provider,
            litellm_model=model_data.litellm_model,
            api_base=model_data.api_base,
            api_key_env=model_data.api_key_env,
            api_key_required=model_data.api_key_required,
            max_tokens=model_data.max_tokens,
            max_output_tokens=model_data.max_output_tokens,
            input_cost_per_token=model_data.input_cost_per_token,
            output_cost_per_token=model_data.output_cost_per_token,
            supports_function_calling=model_data.supports_function_calling,
            supports_vision=model_data.supports_vision,
            supports_streaming=model_data.supports_streaming,
            is_active=model_data.is_active,
            description=model_data.description,
            tags=model_data.tags
        )

        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Model {model_id} not found"
            )

        # Trigger config rebuild
        await db_manager.trigger_config_rebuild()

        logger.info(f"Model {model_id} updated by {user.user_id}")

        return {"message": f"Model {model_id} updated successfully. Config rebuild triggered."}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating model {model_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update model: {str(e)}"
        )


@router.delete("/{model_id}", response_model=MessageResponse)
async def delete_model(
    model_id: int,
    user: UserSession = Depends(require_admin)
):
    """
    Soft delete model (admin only).

    Sets is_active = FALSE instead of physically deleting.

    Args:
        model_id: Model ID to delete

    Returns:
        Success message
    """
    try:
        if not db_manager.pool:
            await db_manager.initialize()

        # Soft delete
        success = await db_manager.delete_model(model_id)

        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Model {model_id} not found or already deleted"
            )

        # Trigger config rebuild
        await db_manager.trigger_config_rebuild()

        logger.info(f"Model {model_id} soft deleted by {user.user_id}")

        return {"message": f"Model {model_id} deleted successfully. Config rebuild triggered."}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting model {model_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete model: {str(e)}"
        )


@router.post("/{model_id}/toggle", response_model=MessageResponse)
async def toggle_model(
    model_id: int,
    user: UserSession = Depends(require_admin)
):
    """
    Toggle model active status (admin only).

    Flips is_active between TRUE and FALSE.

    Args:
        model_id: Model ID to toggle

    Returns:
        Success message
    """
    try:
        if not db_manager.pool:
            await db_manager.initialize()

        # Toggle status
        success = await db_manager.toggle_model_status(model_id)

        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Model {model_id} not found"
            )

        # Trigger config rebuild
        await db_manager.trigger_config_rebuild()

        logger.info(f"Model {model_id} status toggled by {user.user_id}")

        return {"message": f"Model {model_id} status toggled successfully. Config rebuild triggered."}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error toggling model {model_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to toggle model status: {str(e)}"
        )


@router.post("/rebuild-config", response_model=MessageResponse)
async def rebuild_config(user: UserSession = Depends(require_admin)):
    """
    Manually trigger config.yaml rebuild (admin only).

    Sends PostgreSQL NOTIFY to auto_sync_models.py listener.

    Returns:
        Success message
    """
    try:
        if not db_manager.pool:
            await db_manager.initialize()

        await db_manager.trigger_config_rebuild()

        logger.info(f"Manual config rebuild triggered by {user.user_id}")

        return {"message": "Config rebuild notification sent successfully"}

    except Exception as e:
        logger.error(f"Error triggering config rebuild: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to trigger config rebuild: {str(e)}"
        )
