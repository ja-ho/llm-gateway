# LLM Provider Configuration: YAML to Database Migration Plan

## 📋 Overview

**Current**: Provider configs managed in YAML files
**Future**: Dynamic provider management via PostgreSQL database
**Timeline**: Phase 3 (after current YAML system is stable)

## 🎯 Migration Goals

1. **Dynamic Management**: Enable/disable providers without code changes or restarts
2. **UI Administration**: Web interface for provider configuration
3. **Version Control**: Track configuration changes over time
4. **Multi-Tenant**: Support different provider configs per tenant/team
5. **Backward Compatibility**: Keep YAML as backup/export format

## 📊 Database Schema Design

```sql
-- Provider definitions
CREATE TABLE llm_providers (
    id SERIAL PRIMARY KEY,
    name VARCHAR(50) UNIQUE NOT NULL,              -- e.g., 'anthropic', 'openai'
    display_name VARCHAR(100) NOT NULL,             -- e.g., 'Anthropic', 'OpenAI'
    api_key_env VARCHAR(50),                        -- Environment variable name
    secret_key_env VARCHAR(50),                     -- For providers like Baidu
    enabled BOOLEAN DEFAULT true,
    description TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    -- Metadata
    provider_type VARCHAR(20),                      -- 'llm', 'embedding', 'vision'
    region VARCHAR(20),                             -- 'us', 'cn', 'eu'
    pricing_tier VARCHAR(20),                       -- 'free', 'paid', 'enterprise'

    -- Configuration
    default_timeout INT DEFAULT 600,
    max_retries INT DEFAULT 3,
    rate_limit_rpm INT,                             -- Requests per minute

    -- Health tracking
    last_health_check TIMESTAMP,
    health_status VARCHAR(20),                      -- 'healthy', 'degraded', 'down'
    consecutive_failures INT DEFAULT 0
);

-- Model definitions
CREATE TABLE llm_models (
    id SERIAL PRIMARY KEY,
    provider_id INT REFERENCES llm_providers(id) ON DELETE CASCADE,
    model_name VARCHAR(100) NOT NULL,               -- User-facing name
    litellm_model VARCHAR(200) NOT NULL,            -- LiteLLM format: provider/model
    enabled BOOLEAN DEFAULT true,

    -- Constraints
    max_tokens INT,
    max_output_tokens INT,

    -- Pricing (per token)
    input_cost_per_token DECIMAL(12,10),
    output_cost_per_token DECIMAL(12,10),

    -- Capabilities
    supports_function_calling BOOLEAN DEFAULT false,
    supports_vision BOOLEAN DEFAULT false,
    supports_streaming BOOLEAN DEFAULT true,

    -- Metadata
    description TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    -- Priority and routing
    priority INT DEFAULT 0,                          -- For load balancing
    fallback_model_id INT REFERENCES llm_models(id),

    UNIQUE(provider_id, model_name)
);

-- Configuration history (audit trail)
CREATE TABLE provider_config_history (
    id SERIAL PRIMARY KEY,
    provider_id INT REFERENCES llm_providers(id) ON DELETE CASCADE,
    action VARCHAR(20) NOT NULL,                     -- 'create', 'update', 'enable', 'disable'
    changed_by VARCHAR(100),                         -- User/system that made the change
    changes JSONB,                                   -- JSON diff of what changed
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Model usage tracking
CREATE TABLE model_usage_stats (
    id SERIAL PRIMARY KEY,
    model_id INT REFERENCES llm_models(id) ON DELETE CASCADE,
    date DATE NOT NULL,
    request_count INT DEFAULT 0,
    total_tokens INT DEFAULT 0,
    total_cost DECIMAL(10,4) DEFAULT 0,
    error_count INT DEFAULT 0,
    avg_latency_ms INT,

    UNIQUE(model_id, date)
);

-- Provider health checks
CREATE TABLE provider_health_logs (
    id SERIAL PRIMARY KEY,
    provider_id INT REFERENCES llm_providers(id) ON DELETE CASCADE,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    status VARCHAR(20),                              -- 'success', 'failure', 'timeout'
    response_time_ms INT,
    error_message TEXT
);

-- Indexes for performance
CREATE INDEX idx_providers_enabled ON llm_providers(enabled);
CREATE INDEX idx_models_enabled ON llm_models(enabled);
CREATE INDEX idx_models_provider ON llm_models(provider_id);
CREATE INDEX idx_usage_stats_date ON model_usage_stats(date);
CREATE INDEX idx_health_logs_timestamp ON provider_health_logs(timestamp);
```

## 🔄 Migration Process

### Phase 1: Preparation (Current - YAML System)
- ✅ Implement YAML-based config system
- ✅ Create provider config files
- ✅ Build config.yaml generator
- ✅ Test with multiple providers

### Phase 2: Database Schema (Week 1-2)
1. **Create migration scripts**
   ```bash
   alembic init migrations
   alembic revision -m "create_llm_provider_tables"
   ```

2. **Implement data models** (SQLAlchemy)
   ```python
   # models/llm_provider.py
   class LLMProvider(Base):
       __tablename__ = 'llm_providers'
       # ... fields

   class LLMModel(Base):
       __tablename__ = 'llm_models'
       # ... fields
   ```

3. **Create import script**
   ```bash
   python scripts/import_yaml_to_db.py
   ```

### Phase 3: Hybrid Mode (Week 3-4)
- **Dual-read system**: Read from both YAML and DB
- **Validation**: Compare YAML vs DB configs
- **Gradual migration**: Move teams one by one
- **Fallback**: Keep YAML as backup

### Phase 4: DB-First (Week 5-6)
- **Admin UI**: Web interface for config management
- **API endpoints**: CRUD operations for providers/models
- **Real-time updates**: No restart required
- **YAML export**: Backup/version control

### Phase 5: Full Migration (Week 7+)
- **Remove YAML dependency**: DB is source of truth
- **Keep YAML export**: For backup and GitOps
- **Monitoring dashboard**: Provider health, usage stats
- **Auto-scaling**: Based on usage patterns

## 📝 Migration Script Example

```python
#!/usr/bin/env python3
"""
Migrate YAML configs to PostgreSQL
Usage: python scripts/migrate_yaml_to_db.py
"""

import yaml
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from models import LLMProvider, LLMModel

class YAMLToDBMigrator:
    def __init__(self, config_dir: Path, db_url: str):
        self.config_dir = config_dir
        self.engine = create_engine(db_url)
        self.Session = sessionmaker(bind=self.engine)

    def import_provider(self, yaml_path: Path):
        """Import single provider YAML to database"""
        with open(yaml_path) as f:
            config = yaml.safe_load(f)

        session = self.Session()
        try:
            # Create provider
            provider_info = config['provider']
            provider = LLMProvider(
                name=provider_info['name'],
                display_name=provider_info['display_name'],
                api_key_env=provider_info.get('api_key_env'),
                description=provider_info.get('description'),
                enabled=True
            )
            session.add(provider)
            session.flush()

            # Create models
            for model_config in config.get('models', []):
                model = LLMModel(
                    provider_id=provider.id,
                    model_name=model_config['model_name'],
                    litellm_model=model_config['litellm_params']['model'],
                    max_tokens=model_config['model_info'].get('max_tokens'),
                    # ... other fields
                )
                session.add(model)

            session.commit()
            print(f"✓ Imported {provider.name}")

        except Exception as e:
            session.rollback()
            print(f"✗ Error importing {yaml_path}: {e}")
        finally:
            session.close()

    def run(self):
        """Import all providers"""
        providers_dir = self.config_dir / 'providers'
        for yaml_file in providers_dir.glob('*.yaml'):
            self.import_provider(yaml_file)

if __name__ == '__main__':
    migrator = YAMLToDBMigrator(
        config_dir=Path('config'),
        db_url='postgresql://user:pass@localhost/llm_gateway'
    )
    migrator.run()
```

## 🎨 Admin UI Features

### Provider Management
- **List Providers**: Grid view with enable/disable toggle
- **Add Provider**: Form with validation
- **Edit Provider**: Update settings without restart
- **Health Dashboard**: Real-time status monitoring

### Model Management
- **List Models**: Filter by provider, capability
- **Bulk Enable/Disable**: Select multiple models
- **Cost Calculator**: Estimate pricing
- **Usage Analytics**: Charts and graphs

### Configuration Export/Import
- **Export to YAML**: Backup current config
- **Import from YAML**: Bulk update
- **Version History**: Track changes over time
- **Rollback**: Revert to previous config

## 🔒 Security Considerations

1. **API Key Storage**: Never store actual keys in database
   - Keep using environment variables
   - Only store env var names in DB

2. **Access Control**: Role-based permissions
   - Admin: Full access
   - Manager: Enable/disable only
   - Viewer: Read-only

3. **Audit Trail**: Log all configuration changes
   - Who changed what and when
   - Automated alerts for sensitive changes

## 📊 Benefits of DB Migration

| Aspect | YAML (Current) | Database (Future) |
|--------|----------------|-------------------|
| **Configuration** | Manual file edit | Web UI / API |
| **Updates** | Requires rebuild | Instant, no restart |
| **Version Control** | Git commits | Audit trail in DB |
| **Multi-Tenant** | Separate files | Per-tenant configs |
| **Monitoring** | External tools | Built-in dashboard |
| **Cost Tracking** | Manual | Automated |
| **Health Checks** | Manual | Automated |
| **A/B Testing** | Complex | Easy (priority/routing) |

## 🚀 Quick Start (Post-Migration)

```python
# Enable a provider dynamically
provider = db.query(LLMProvider).filter_by(name='zhipu').first()
provider.enabled = True
db.commit()
# No restart needed!

# Add a new model
model = LLMModel(
    provider_id=provider.id,
    model_name='glm-4-plus',
    litellm_model='zhipuai/glm-4-plus',
    enabled=True
)
db.add(model)
db.commit()
```

## 📅 Timeline Summary

- **Now - Week 2**: YAML system (✅ Complete)
- **Week 3-4**: Database schema + import script
- **Week 5-6**: Admin UI development
- **Week 7-8**: Testing + gradual rollout
- **Week 9+**: Full DB-first mode

## 🎯 Success Criteria

- ✅ Zero downtime during migration
- ✅ All existing providers migrated successfully
- ✅ Admin UI fully functional
- ✅ Performance equal or better than YAML
- ✅ YAML export/import working
- ✅ Audit trail complete
