"""
Unit tests for Model CRUD operations (Admin Dashboard)

Tests the database methods for model management:
1. get_all_models()
2. get_model_by_id()
3. create_model()
4. update_model()
5. delete_model() (soft delete)
6. toggle_model_status()
7. trigger_config_rebuild()

Note: These are logic tests using mock objects, no real database connection needed.
"""

import pytest
from typing import List, Dict, Any, Optional
from datetime import datetime


# ============================================================================
# Mock Database Manager for Testing
# ============================================================================

class MockModelManager:
    """Mock database manager for model CRUD operations"""

    def __init__(self):
        # In-memory model storage
        self.models: Dict[int, Dict[str, Any]] = {}
        self.next_id = 1
        self.notify_called = False

    async def get_all_models(self) -> List[Dict[str, Any]]:
        """Get all models"""
        return list(self.models.values())

    async def get_model_by_id(self, model_id: int) -> Optional[Dict[str, Any]]:
        """Get single model by ID"""
        return self.models.get(model_id)

    async def create_model(
        self,
        model_name: str,
        provider: str,
        litellm_model: str,
        api_base: Optional[str] = None,
        api_key_env: Optional[str] = None,
        api_key_required: bool = True,
        max_tokens: int = 128000,
        max_output_tokens: Optional[int] = None,
        input_cost_per_token: float = 0.0,
        output_cost_per_token: float = 0.0,
        supports_function_calling: bool = False,
        supports_vision: bool = False,
        supports_streaming: bool = True,
        is_active: bool = True,
        description: Optional[str] = None,
        tags: Optional[List[str]] = None
    ) -> Optional[int]:
        """Create new model"""
        model_id = self.next_id
        self.next_id += 1

        self.models[model_id] = {
            'id': model_id,
            'model_name': model_name,
            'provider': provider,
            'litellm_model': litellm_model,
            'api_base': api_base,
            'api_key_env': api_key_env,
            'api_key_required': api_key_required,
            'max_tokens': max_tokens,
            'max_output_tokens': max_output_tokens,
            'input_cost_per_token': input_cost_per_token,
            'output_cost_per_token': output_cost_per_token,
            'supports_function_calling': supports_function_calling,
            'supports_vision': supports_vision,
            'supports_streaming': supports_streaming,
            'is_active': is_active,
            'description': description,
            'tags': tags,
            'created_at': datetime.now(),
            'updated_at': datetime.now()
        }

        return model_id

    async def update_model(
        self,
        model_id: int,
        **kwargs
    ) -> bool:
        """Update existing model (only provided fields)"""
        if model_id not in self.models:
            return False

        # Update only provided fields
        for key, value in kwargs.items():
            if value is not None:
                self.models[model_id][key] = value

        self.models[model_id]['updated_at'] = datetime.now()
        return True

    async def delete_model(self, model_id: int) -> bool:
        """Soft delete model (set is_active = FALSE)"""
        if model_id not in self.models:
            return False

        if not self.models[model_id]['is_active']:
            return False  # Already deleted

        self.models[model_id]['is_active'] = False
        self.models[model_id]['updated_at'] = datetime.now()
        return True

    async def toggle_model_status(self, model_id: int) -> bool:
        """Toggle model is_active status"""
        if model_id not in self.models:
            return False

        self.models[model_id]['is_active'] = not self.models[model_id]['is_active']
        self.models[model_id]['updated_at'] = datetime.now()
        return True

    async def trigger_config_rebuild(self) -> None:
        """Send PostgreSQL NOTIFY (mocked)"""
        self.notify_called = True


# ============================================================================
# Test Get All Models
# ============================================================================

class TestGetAllModels:
    """Test get_all_models() functionality"""

    @pytest.mark.asyncio
    async def test_get_all_models_empty(self):
        """Test getting models when database is empty"""
        manager = MockModelManager()
        models = await manager.get_all_models()
        assert models == []

    @pytest.mark.asyncio
    async def test_get_all_models_multiple(self):
        """Test getting multiple models"""
        manager = MockModelManager()

        # Create 3 models
        await manager.create_model(
            model_name="gpt-4o",
            provider="openai",
            litellm_model="openai/gpt-4o"
        )
        await manager.create_model(
            model_name="claude-opus-4",
            provider="anthropic",
            litellm_model="anthropic/claude-opus-4"
        )
        await manager.create_model(
            model_name="llama3.1-70b",
            provider="ollama",
            litellm_model="ollama/llama3.1:70b"
        )

        models = await manager.get_all_models()
        assert len(models) == 3
        assert models[0]['model_name'] == "gpt-4o"
        assert models[1]['model_name'] == "claude-opus-4"
        assert models[2]['model_name'] == "llama3.1-70b"


# ============================================================================
# Test Get Model By ID
# ============================================================================

class TestGetModelById:
    """Test get_model_by_id() functionality"""

    @pytest.mark.asyncio
    async def test_get_model_by_id_found(self):
        """Test getting existing model"""
        manager = MockModelManager()

        model_id = await manager.create_model(
            model_name="gpt-4o",
            provider="openai",
            litellm_model="openai/gpt-4o"
        )

        model = await manager.get_model_by_id(model_id)
        assert model is not None
        assert model['id'] == model_id
        assert model['model_name'] == "gpt-4o"

    @pytest.mark.asyncio
    async def test_get_model_by_id_not_found(self):
        """Test getting non-existent model"""
        manager = MockModelManager()

        model = await manager.get_model_by_id(999)
        assert model is None


# ============================================================================
# Test Create Model
# ============================================================================

class TestCreateModel:
    """Test create_model() functionality"""

    @pytest.mark.asyncio
    async def test_create_model_minimal(self):
        """Test creating model with minimal fields"""
        manager = MockModelManager()

        model_id = await manager.create_model(
            model_name="test-model",
            provider="test",
            litellm_model="test/model"
        )

        assert model_id is not None
        assert model_id == 1

        # Verify stored model
        model = await manager.get_model_by_id(model_id)
        assert model['model_name'] == "test-model"
        assert model['provider'] == "test"
        assert model['litellm_model'] == "test/model"
        assert model['is_active'] is True
        assert model['max_tokens'] == 128000

    @pytest.mark.asyncio
    async def test_create_model_full(self):
        """Test creating model with all fields"""
        manager = MockModelManager()

        model_id = await manager.create_model(
            model_name="gpt-4o",
            provider="openai",
            litellm_model="openai/gpt-4o",
            api_base="https://api.openai.com/v1",
            api_key_env="OPENAI_API_KEY",
            api_key_required=True,
            max_tokens=128000,
            max_output_tokens=4096,
            input_cost_per_token=0.000005,
            output_cost_per_token=0.000015,
            supports_function_calling=True,
            supports_vision=True,
            supports_streaming=True,
            is_active=True,
            description="GPT-4 Omni model",
            tags=["multimodal", "production"]
        )

        model = await manager.get_model_by_id(model_id)
        assert model['model_name'] == "gpt-4o"
        assert model['api_base'] == "https://api.openai.com/v1"
        assert model['max_output_tokens'] == 4096
        assert model['supports_function_calling'] is True
        assert model['supports_vision'] is True
        assert model['tags'] == ["multimodal", "production"]

    @pytest.mark.asyncio
    async def test_create_model_auto_increment_id(self):
        """Test that model IDs auto-increment"""
        manager = MockModelManager()

        id1 = await manager.create_model(
            model_name="model1",
            provider="test",
            litellm_model="test/model1"
        )
        id2 = await manager.create_model(
            model_name="model2",
            provider="test",
            litellm_model="test/model2"
        )
        id3 = await manager.create_model(
            model_name="model3",
            provider="test",
            litellm_model="test/model3"
        )

        assert id1 == 1
        assert id2 == 2
        assert id3 == 3


# ============================================================================
# Test Update Model
# ============================================================================

class TestUpdateModel:
    """Test update_model() functionality"""

    @pytest.mark.asyncio
    async def test_update_model_single_field(self):
        """Test updating single field"""
        manager = MockModelManager()

        model_id = await manager.create_model(
            model_name="gpt-4o",
            provider="openai",
            litellm_model="openai/gpt-4o"
        )

        # Update only model_name
        success = await manager.update_model(
            model_id=model_id,
            model_name="gpt-4o-updated"
        )

        assert success is True

        model = await manager.get_model_by_id(model_id)
        assert model['model_name'] == "gpt-4o-updated"
        assert model['provider'] == "openai"  # Unchanged

    @pytest.mark.asyncio
    async def test_update_model_multiple_fields(self):
        """Test updating multiple fields"""
        manager = MockModelManager()

        model_id = await manager.create_model(
            model_name="test-model",
            provider="test",
            litellm_model="test/model",
            max_tokens=100000,
            is_active=True
        )

        # Update multiple fields
        success = await manager.update_model(
            model_id=model_id,
            max_tokens=200000,
            input_cost_per_token=0.00001,
            is_active=False
        )

        assert success is True

        model = await manager.get_model_by_id(model_id)
        assert model['max_tokens'] == 200000
        assert model['input_cost_per_token'] == 0.00001
        assert model['is_active'] is False

    @pytest.mark.asyncio
    async def test_update_model_not_found(self):
        """Test updating non-existent model"""
        manager = MockModelManager()

        success = await manager.update_model(
            model_id=999,
            model_name="updated"
        )

        assert success is False


# ============================================================================
# Test Delete Model
# ============================================================================

class TestDeleteModel:
    """Test delete_model() functionality (soft delete)"""

    @pytest.mark.asyncio
    async def test_delete_model_success(self):
        """Test successful soft delete"""
        manager = MockModelManager()

        model_id = await manager.create_model(
            model_name="test-model",
            provider="test",
            litellm_model="test/model"
        )

        # Verify initially active
        model = await manager.get_model_by_id(model_id)
        assert model['is_active'] is True

        # Delete (soft delete)
        success = await manager.delete_model(model_id)
        assert success is True

        # Verify is_active = FALSE
        model = await manager.get_model_by_id(model_id)
        assert model['is_active'] is False

    @pytest.mark.asyncio
    async def test_delete_model_already_deleted(self):
        """Test deleting already deleted model"""
        manager = MockModelManager()

        model_id = await manager.create_model(
            model_name="test-model",
            provider="test",
            litellm_model="test/model"
        )

        # First delete
        await manager.delete_model(model_id)

        # Second delete should return False
        success = await manager.delete_model(model_id)
        assert success is False

    @pytest.mark.asyncio
    async def test_delete_model_not_found(self):
        """Test deleting non-existent model"""
        manager = MockModelManager()

        success = await manager.delete_model(999)
        assert success is False


# ============================================================================
# Test Toggle Model Status
# ============================================================================

class TestToggleModelStatus:
    """Test toggle_model_status() functionality"""

    @pytest.mark.asyncio
    async def test_toggle_active_to_inactive(self):
        """Test toggling active → inactive"""
        manager = MockModelManager()

        model_id = await manager.create_model(
            model_name="test-model",
            provider="test",
            litellm_model="test/model",
            is_active=True
        )

        # Toggle (active → inactive)
        success = await manager.toggle_model_status(model_id)
        assert success is True

        model = await manager.get_model_by_id(model_id)
        assert model['is_active'] is False

    @pytest.mark.asyncio
    async def test_toggle_inactive_to_active(self):
        """Test toggling inactive → active"""
        manager = MockModelManager()

        model_id = await manager.create_model(
            model_name="test-model",
            provider="test",
            litellm_model="test/model",
            is_active=False
        )

        # Toggle (inactive → active)
        success = await manager.toggle_model_status(model_id)
        assert success is True

        model = await manager.get_model_by_id(model_id)
        assert model['is_active'] is True

    @pytest.mark.asyncio
    async def test_toggle_multiple_times(self):
        """Test toggling multiple times"""
        manager = MockModelManager()

        model_id = await manager.create_model(
            model_name="test-model",
            provider="test",
            litellm_model="test/model",
            is_active=True
        )

        # Toggle 1: active → inactive
        await manager.toggle_model_status(model_id)
        model = await manager.get_model_by_id(model_id)
        assert model['is_active'] is False

        # Toggle 2: inactive → active
        await manager.toggle_model_status(model_id)
        model = await manager.get_model_by_id(model_id)
        assert model['is_active'] is True

        # Toggle 3: active → inactive
        await manager.toggle_model_status(model_id)
        model = await manager.get_model_by_id(model_id)
        assert model['is_active'] is False

    @pytest.mark.asyncio
    async def test_toggle_not_found(self):
        """Test toggling non-existent model"""
        manager = MockModelManager()

        success = await manager.toggle_model_status(999)
        assert success is False


# ============================================================================
# Test Config Rebuild Trigger
# ============================================================================

class TestConfigRebuildTrigger:
    """Test trigger_config_rebuild() functionality"""

    @pytest.mark.asyncio
    async def test_trigger_config_rebuild(self):
        """Test config rebuild notification"""
        manager = MockModelManager()

        assert manager.notify_called is False

        await manager.trigger_config_rebuild()

        assert manager.notify_called is True


# ============================================================================
# Test Integration Scenarios
# ============================================================================

class TestModelCRUDIntegration:
    """Test complete CRUD workflows"""

    @pytest.mark.asyncio
    async def test_full_crud_workflow(self):
        """Test complete create → read → update → delete workflow"""
        manager = MockModelManager()

        # CREATE
        model_id = await manager.create_model(
            model_name="gpt-4o",
            provider="openai",
            litellm_model="openai/gpt-4o",
            max_tokens=128000,
            is_active=True
        )
        assert model_id == 1

        # READ (get by ID)
        model = await manager.get_model_by_id(model_id)
        assert model['model_name'] == "gpt-4o"
        assert model['is_active'] is True

        # UPDATE
        await manager.update_model(
            model_id=model_id,
            max_tokens=200000
        )
        model = await manager.get_model_by_id(model_id)
        assert model['max_tokens'] == 200000

        # TOGGLE
        await manager.toggle_model_status(model_id)
        model = await manager.get_model_by_id(model_id)
        assert model['is_active'] is False

        # DELETE (soft delete)
        success = await manager.delete_model(model_id)
        assert success is False  # Already inactive

        # Restore and delete
        await manager.toggle_model_status(model_id)
        success = await manager.delete_model(model_id)
        assert success is True

    @pytest.mark.asyncio
    async def test_create_multiple_providers(self):
        """Test creating models from different providers"""
        manager = MockModelManager()

        # Create models from different providers
        await manager.create_model(
            model_name="gpt-4o",
            provider="openai",
            litellm_model="openai/gpt-4o"
        )
        await manager.create_model(
            model_name="claude-opus-4",
            provider="anthropic",
            litellm_model="anthropic/claude-opus-4"
        )
        await manager.create_model(
            model_name="gemini-pro",
            provider="google",
            litellm_model="google/gemini-pro"
        )

        models = await manager.get_all_models()
        assert len(models) == 3

        providers = [m['provider'] for m in models]
        assert "openai" in providers
        assert "anthropic" in providers
        assert "google" in providers
