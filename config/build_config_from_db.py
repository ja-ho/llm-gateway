#!/usr/bin/env python3
"""
LiteLLM Config Builder - PostgreSQL Version
Generates config.yaml from PostgreSQL llm_models table
"""

import yaml
import asyncpg
import asyncio
import os
import sys
from pathlib import Path
from typing import Dict, List, Any


class DatabaseConfigBuilder:
    """Build LiteLLM config from PostgreSQL instead of YAML files."""

    def __init__(self, output_file: str = "config.yaml"):
        self.output_file = Path(__file__).parent.parent / output_file

        # PostgreSQL connection
        self.pg_host = os.getenv("POSTGRES_HOST", "localhost")
        self.pg_port = int(os.getenv("POSTGRES_PORT", "5432"))
        self.pg_db = os.getenv("POSTGRES_DB", "llm_gateway")
        self.pg_user = os.getenv("POSTGRES_USER", "postgres")
        self.pg_password = os.getenv("POSTGRES_PASSWORD", "")

    async def fetch_models_from_db(self) -> List[Dict[str, Any]]:
        """Fetch active models from PostgreSQL."""
        conn = await asyncpg.connect(
            host=self.pg_host,
            port=self.pg_port,
            database=self.pg_db,
            user=self.pg_user,
            password=self.pg_password
        )

        try:
            rows = await conn.fetch("""
                SELECT
                    model_name,
                    provider,
                    litellm_model,
                    api_base,
                    api_key_env,
                    api_key_required,
                    max_tokens,
                    max_output_tokens,
                    input_cost_per_token,
                    output_cost_per_token,
                    supports_function_calling,
                    supports_vision
                FROM llm_models
                WHERE is_active = TRUE
                ORDER BY provider, model_name
            """)

            models = []
            for row in rows:
                # Check if API key is available (if required)
                if row['api_key_required'] and row['api_key_env']:
                    api_key = os.getenv(row['api_key_env'], "").strip()
                    if not api_key or api_key.startswith("XXXX"):
                        print(f"[SKIP] {row['model_name']}: API key not set ({row['api_key_env']})")
                        continue

                model_config = {
                    "model_name": row['model_name'],
                    "litellm_params": {
                        "model": row['litellm_model']
                    }
                }

                # Add API key if required
                if row['api_key_required'] and row['api_key_env']:
                    model_config["litellm_params"]["api_key"] = f"os.environ/{row['api_key_env']}"

                # Add API base if specified (for OpenAI-compatible endpoints)
                if row['api_base']:
                    model_config["litellm_params"]["api_base"] = row['api_base']

                # Add model metadata
                model_config["model_info"] = {
                    "max_tokens": row['max_tokens'],
                    "max_output_tokens": row['max_output_tokens'],
                    "input_cost_per_token": float(row['input_cost_per_token']) if row['input_cost_per_token'] else 0,
                    "output_cost_per_token": float(row['output_cost_per_token']) if row['output_cost_per_token'] else 0,
                    "supports_function_calling": row['supports_function_calling'],
                    "supports_vision": row['supports_vision']
                }

                models.append(model_config)
                print(f"[OK] Loaded {row['model_name']} ({row['provider']})")

            return models

        finally:
            await conn.close()

    def load_litellm_settings(self) -> Dict[str, Any]:
        """Load LiteLLM settings from YAML file."""
        settings_file = Path(__file__).parent / "litellm_settings.yaml"

        try:
            with open(settings_file, 'r', encoding='utf-8') as f:
                return yaml.safe_load(f) or {}
        except FileNotFoundError:
            print(f"WARNING: {settings_file} not found, using defaults")
            return {
                "litellm_settings": {
                    "callbacks": ["custom_callback.TokenBucketLimiter"],
                    "success_callback": ["custom_callback.TokenBucketLimiter"],
                    "failure_callback": ["custom_callback.TokenBucketLimiter"],
                    "num_retries": 3,
                    "request_timeout": 600,
                    "stream": True,
                    "drop_params": False,
                    "cache": True,
                    "cache_params": {
                        "type": "redis",
                        "host": "os.environ/REDIS_HOST",
                        "port": "os.environ/REDIS_PORT",
                        "ttl": 3600
                    }
                },
                "general_settings": {
                    "master_key": "os.environ/LITELLM_MASTER_KEY",
                    "proxy_server_url": "http://0.0.0.0:4000",
                    "set_verbose": True
                },
                "router_settings": {
                    "routing_strategy": "simple-shuffle",
                    "num_retries": 3,
                    "timeout": 600,
                    "enable_pre_call_checks": True
                }
            }

    async def build_config(self):
        """Build complete LiteLLM config from PostgreSQL."""
        print("=" * 60)
        print("Building LiteLLM Config from PostgreSQL")
        print("=" * 60)

        # Fetch models from PostgreSQL
        models = await self.fetch_models_from_db()

        if not models:
            print("\n❌ ERROR: No models loaded! Check PostgreSQL connection and llm_models table.")
            sys.exit(1)

        # Load settings
        settings = self.load_litellm_settings()

        # Build final config
        config = {
            "model_list": models,
            **settings
        }

        # Write to file
        with open(self.output_file, 'w', encoding='utf-8') as f:
            # Add header
            f.write("# LiteLLM Proxy Server Configuration\n")
            f.write("# Auto-generated from PostgreSQL llm_models table\n")
            f.write("# DO NOT EDIT MANUALLY - Changes will be overwritten\n")
            f.write("#\n")
            f.write("# To modify:\n")
            f.write("#   1. Update llm_models table in PostgreSQL\n")
            f.write("#   2. Run: python config/build_config_from_db.py\n")
            f.write("#\n\n")

            yaml.dump(config, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

        print("\n" + "=" * 60)
        print(f"✅ Config generated: {self.output_file}")
        print(f"   Total models: {len(models)}")
        print("=" * 60)


async def main():
    builder = DatabaseConfigBuilder()
    await builder.build_config()


if __name__ == "__main__":
    asyncio.run(main())
