# Admin Dashboard Guide

## Overview

Web-based admin interface for managing LLM models and policies with real-time config synchronization.

**Features:**
- Model CRUD operations with DataTables UI
- Policy management interface
- Auto-sync config.yaml on model changes (PostgreSQL NOTIFY)
- RESTful API architecture (SPA-ready)

**Access:** http://localhost:8001/admin/dashboard (requires admin role)

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│ Admin Dashboard UI (DataTables.js)                      │
│  └─ /admin/dashboard/models                             │
│  └─ /admin/dashboard/policies                           │
└────────────────┬────────────────────────────────────────┘
                 │ AJAX
                 ▼
┌─────────────────────────────────────────────────────────┐
│ REST API (/api/v1/admin/models)                         │
│  ├─ GET /models          - List all models              │
│  ├─ POST /models         - Create model                 │
│  ├─ GET /models/{id}     - Get model details            │
│  ├─ PUT /models/{id}     - Update model                 │
│  ├─ DELETE /models/{id}  - Soft delete (is_active=false)│
│  └─ POST /models/{id}/toggle - Toggle active status     │
└────────────────┬────────────────────────────────────────┘
                 │
                 ▼
┌─────────────────────────────────────────────────────────┐
│ Database (PostgreSQL)                                   │
│  └─ llm_models table                                    │
│      └─ TRIGGER: notify_llm_models_changed()            │
└────────────────┬────────────────────────────────────────┘
                 │ NOTIFY
                 ▼
┌─────────────────────────────────────────────────────────┐
│ auto_sync_models.py (Background Listener)               │
│  └─ Receives PostgreSQL NOTIFY                          │
│  └─ Triggers: python config/build_config.py             │
│  └─ Rebuilds: config.yaml                               │
└─────────────────────────────────────────────────────────┘
```

## Model Management

### UI Features

**Page:** http://localhost:8001/admin/dashboard/models

- **Search:** Full-text search across all columns
- **Sort:** Click column headers to sort
- **Pagination:** 10/25/50/100 rows per page
- **Filters:** Provider, active status
- **Actions:** Edit, Delete, Toggle status per row

### API Endpoints

#### List All Models
```bash
GET /api/v1/admin/models

Response:
[
  {
    "id": 1,
    "model_name": "claude-3-5-sonnet-20241022",
    "provider": "anthropic",
    "litellm_model": "anthropic/claude-3-5-sonnet-20241022",
    "max_tokens": 200000,
    "input_cost_per_token": 0.000003,
    "output_cost_per_token": 0.000015,
    "is_active": true,
    ...
  }
]
```

#### Create Model
```bash
POST /api/v1/admin/models
Content-Type: application/json

{
  "model_name": "gpt-4o",
  "provider": "openai",
  "litellm_model": "openai/gpt-4o",
  "max_tokens": 128000,
  "input_cost_per_token": 0.0000025,
  "output_cost_per_token": 0.00001,
  "supports_streaming": true,
  "is_active": true
}

Response:
{
  "model_id": 25,
  "message": "Model created successfully"
}
```

#### Update Model
```bash
PUT /api/v1/admin/models/{id}
Content-Type: application/json

{
  "is_active": false,
  "description": "Deprecated - use gpt-4o-mini instead"
}

Response:
{
  "message": "Model updated successfully"
}
```

#### Toggle Status
```bash
POST /api/v1/admin/models/{id}/toggle

Response:
{
  "message": "Model status toggled to inactive"
}
```

#### Delete Model (Soft Delete)
```bash
DELETE /api/v1/admin/models/{id}

Response:
{
  "message": "Model deleted successfully"
}
```

## Auto-Sync Configuration

### Setup

1. **Start background listener:**
```bash
python tools/auto_sync_models.py
```

2. **Listener connects to PostgreSQL and waits for NOTIFY events**

3. **On model change (INSERT/UPDATE/DELETE):**
   - PostgreSQL trigger fires
   - NOTIFY sent to `llm_models_changed` channel
   - Listener receives notification
   - Runs `python config/build_config.py`
   - config.yaml rebuilt automatically

### Migration

**Migration 007** adds the NOTIFY trigger:

```sql
-- Function
CREATE FUNCTION notify_llm_models_changed() RETURNS TRIGGER AS $$
BEGIN
    PERFORM pg_notify('llm_models_changed', json_build_object(
        'operation', TG_OP,
        'model_id', NEW.id,
        'model_name', NEW.model_name
    )::text);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Trigger
CREATE TRIGGER llm_models_notify
    AFTER INSERT OR UPDATE OR DELETE ON llm_models
    FOR EACH ROW
    EXECUTE FUNCTION notify_llm_models_changed();
```

**Apply migration:**
```bash
psql -U postgres -d llm_gateway -f migrations/007_model_notify_trigger.sql
```

## Testing

### Unit Tests

```bash
pytest tests/unit/test_model_crud.py -v
# ✅ 20/20 tests passing
```

**Test coverage:**
- Get all models (empty, multiple)
- Get model by ID (found, not found)
- Create model (minimal, full, auto-increment)
- Update model (single field, multiple fields, not found)
- Delete model (success, already deleted, not found)
- Toggle status (active→inactive, inactive→active, multiple times)
- Config rebuild trigger

### Integration Tests

```bash
# Start test database
docker-compose -f docker-compose.test.yml up -d postgres-test

# Run integration tests
pytest tests/integration/test_models_api.py -v
```

## Database Schema

**Table:** `llm_models`

| Column | Type | Description |
|--------|------|-------------|
| id | SERIAL | Primary key |
| model_name | VARCHAR(100) | Display name (e.g., gpt-4o) |
| provider | VARCHAR(50) | Provider (openai, anthropic, etc.) |
| litellm_model | VARCHAR(100) | LiteLLM format (provider/model) |
| api_base | TEXT | Custom API base URL |
| api_key_env | VARCHAR(100) | Environment variable for API key |
| api_key_required | BOOLEAN | Whether API key is required |
| max_tokens | INTEGER | Maximum context tokens |
| max_output_tokens | INTEGER | Maximum output tokens |
| input_cost_per_token | NUMERIC(12,10) | Input cost in USD |
| output_cost_per_token | NUMERIC(12,10) | Output cost in USD |
| supports_function_calling | BOOLEAN | Function calling support |
| supports_vision | BOOLEAN | Vision/image support |
| supports_streaming | BOOLEAN | Streaming support |
| is_active | BOOLEAN | Active status (soft delete) |
| description | TEXT | Model description |
| tags | TEXT[] | Model tags |
| created_at | TIMESTAMP | Creation time |
| updated_at | TIMESTAMP | Last update time |

**Indexes:**
- PRIMARY KEY (id)
- INDEX idx_llm_models_provider (provider)
- INDEX idx_llm_models_active (is_active)

## Files

| File | Lines | Purpose |
|------|-------|---------|
| `auth_service/routers/admin_dashboard.py` | 680 | UI pages (HTML) |
| `auth_service/routers/models_admin.py` | 413 | REST API endpoints |
| `database.py` | +469 | CRUD methods (lines 2109-2537) |
| `migrations/007_model_notify_trigger.sql` | 91 | PostgreSQL NOTIFY trigger |
| `tests/unit/test_model_crud.py` | 646 | Unit tests (20 tests) |
| `tools/auto_sync_models.py` | TBD | Background listener |

## Security

**Authorization:**
- All endpoints require admin role (`require_admin` dependency)
- Session-based authentication via cookies
- CSRF protection via Origin header validation

**Validation:**
- Pydantic models for request validation
- SQL injection protection (parameterized queries)
- Input sanitization for all fields

## Troubleshooting

### Endpoints return 404

**Issue:** Router not registered in app.py

**Fix:**
```python
# auth_service/app.py
from auth_service.routers import admin_dashboard_router, models_admin_router

app.include_router(models_admin_router)
app.include_router(admin_dashboard_router)
```

### Auto-sync not working

**Issue:** Listener not running or trigger not created

**Fix:**
1. Check trigger exists:
```sql
SELECT tgname FROM pg_trigger WHERE tgrelid = 'llm_models'::regclass;
```

2. Start listener:
```bash
python tools/auto_sync_models.py
```

3. Test manually:
```bash
curl -X POST http://localhost:8001/api/v1/admin/models/rebuild-config
```

### Authentication fails

**Issue:** Admin role not assigned

**Fix:**
```sql
UPDATE users SET role = 'sys_admin' WHERE username = 'your_username';
```

## Next Steps

1. **Policy Management UI** - Similar DataTables interface for usage_policies
2. **Bulk Operations** - Import/export models via CSV/JSON
3. **Model Validation** - Test model connectivity before activation
4. **Audit Log** - Track all admin operations
5. **Real-time Dashboard** - Live usage metrics per model

## References

- [Model Management API](../auth_service/routers/models_admin.py)
- [Admin Dashboard UI](../auth_service/routers/admin_dashboard.py)
- [Database Methods](../database.py#L2109-L2537)
- [Migration 007](../migrations/007_model_notify_trigger.sql)
- [Unit Tests](../tests/unit/test_model_crud.py)
