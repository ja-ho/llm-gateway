#!/usr/bin/env python3
"""
Auto-sync llm_models → config.yaml
Listens to PostgreSQL NOTIFY and auto-rebuilds config.yaml when models change
"""

import asyncio
import asyncpg
import subprocess
import os
import sys
import json
from datetime import datetime
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))


class ModelConfigAutoSync:
    """Auto-sync llm_models changes to config.yaml"""

    def __init__(self):
        # PostgreSQL connection
        self.pg_host = os.getenv("POSTGRES_HOST", "localhost")
        self.pg_port = int(os.getenv("POSTGRES_PORT", "5432"))
        self.pg_db = os.getenv("POSTGRES_DB", "llm_gateway")
        self.pg_user = os.getenv("POSTGRES_USER", "postgres")
        self.pg_password = os.getenv("POSTGRES_PASSWORD", "")

        # Docker container name (for restart)
        self.litellm_container = os.getenv("LITELLM_CONTAINER_NAME", "llm-gateway-litellm")

        # Debounce settings (avoid rebuilding too frequently)
        self.rebuild_debounce_seconds = 5
        self.pending_rebuild = False

    async def rebuild_config(self):
        """Rebuild config.yaml from database"""
        print(f"[{datetime.now()}] 🔄 Rebuilding config.yaml...")

        try:
            # Run build_config_from_db.py
            result = subprocess.run(
                ["python", "config/build_config_from_db.py"],
                capture_output=True,
                text=True,
                timeout=30
            )

            if result.returncode == 0:
                print(f"[{datetime.now()}] ✅ Config rebuilt successfully")
                print(result.stdout)
            else:
                print(f"[{datetime.now()}] ❌ Config rebuild failed:")
                print(result.stderr)
                return False

            return True

        except subprocess.TimeoutExpired:
            print(f"[{datetime.now()}] ⏱️  Config rebuild timed out (30s)")
            return False
        except Exception as e:
            print(f"[{datetime.now()}] ❌ Error rebuilding config: {e}")
            return False

    async def restart_litellm(self):
        """Restart LiteLLM container"""
        print(f"[{datetime.now()}] 🔄 Restarting LiteLLM container...")

        try:
            result = subprocess.run(
                ["docker", "restart", self.litellm_container],
                capture_output=True,
                text=True,
                timeout=30
            )

            if result.returncode == 0:
                print(f"[{datetime.now()}] ✅ LiteLLM restarted successfully")
                return True
            else:
                print(f"[{datetime.now()}] ⚠️  LiteLLM restart failed (maybe not running?):")
                print(result.stderr)
                return False

        except subprocess.TimeoutExpired:
            print(f"[{datetime.now()}] ⏱️  LiteLLM restart timed out (30s)")
            return False
        except FileNotFoundError:
            print(f"[{datetime.now()}] ⚠️  Docker not found (running outside container?)")
            return False
        except Exception as e:
            print(f"[{datetime.now()}] ❌ Error restarting LiteLLM: {e}")
            return False

    async def handle_model_change(self, payload):
        """Handle model change notification"""
        try:
            data = json.loads(payload)
            operation = data.get('operation', 'UNKNOWN')
            model_name = data.get('model_name', 'unknown')
            is_active = data.get('is_active')

            print(f"\n[{datetime.now()}] 📢 Model change detected:")
            print(f"  Operation: {operation}")
            print(f"  Model: {model_name}")
            print(f"  Active: {is_active}")

            # Debounce: wait a bit before rebuilding
            if self.pending_rebuild:
                print(f"  ⏳ Rebuild already pending, skipping...")
                return

            self.pending_rebuild = True
            await asyncio.sleep(self.rebuild_debounce_seconds)

            # Rebuild config.yaml
            success = await self.rebuild_config()

            if success:
                # Restart LiteLLM
                await self.restart_litellm()

            self.pending_rebuild = False

        except json.JSONDecodeError:
            print(f"[{datetime.now()}] ⚠️  Invalid JSON payload: {payload}")
        except Exception as e:
            print(f"[{datetime.now()}] ❌ Error handling change: {e}")
            self.pending_rebuild = False

    async def listen_to_changes(self):
        """Listen to PostgreSQL NOTIFY for model changes"""
        print("=" * 60)
        print("LLM Models Auto-Sync")
        print("=" * 60)
        print(f"Database: {self.pg_host}:{self.pg_port}/{self.pg_db}")
        print(f"LiteLLM Container: {self.litellm_container}")
        print(f"Debounce: {self.rebuild_debounce_seconds}s")
        print("=" * 60)

        while True:
            try:
                # Connect to PostgreSQL
                conn = await asyncpg.connect(
                    host=self.pg_host,
                    port=self.pg_port,
                    database=self.pg_db,
                    user=self.pg_user,
                    password=self.pg_password
                )

                print(f"\n[{datetime.now()}] ✅ Connected to PostgreSQL")
                print(f"[{datetime.now()}] 👂 Listening for llm_models changes...")
                print("  (Press Ctrl+C to stop)\n")

                # Listen to channel
                await conn.add_listener('llm_models_changed', self.handle_model_change)

                # Keep connection alive
                while True:
                    await asyncio.sleep(1)

            except asyncpg.PostgresConnectionError as e:
                print(f"\n[{datetime.now()}] ⚠️  PostgreSQL connection lost: {e}")
                print(f"[{datetime.now()}] 🔄 Reconnecting in 5s...")
                await asyncio.sleep(5)

            except KeyboardInterrupt:
                print(f"\n[{datetime.now()}] 🛑 Stopped by user")
                break

            except Exception as e:
                print(f"\n[{datetime.now()}] ❌ Unexpected error: {e}")
                print(f"[{datetime.now()}] 🔄 Restarting in 5s...")
                await asyncio.sleep(5)

            finally:
                if 'conn' in locals():
                    await conn.close()


async def main():
    sync = ModelConfigAutoSync()
    await sync.listen_to_changes()


if __name__ == "__main__":
    asyncio.run(main())
