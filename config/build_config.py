#!/usr/bin/env python3
"""
LiteLLM Config Builder
Generates config.yaml by merging enabled provider configs
"""

import yaml
import sys
import os
import argparse
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple

class ConfigBuilder:
    def __init__(self, config_dir: Path):
        self.config_dir = config_dir
        self.enabled_file = config_dir / "enabled.yaml"
        self.settings_file = config_dir / "litellm_settings.yaml"
        self.output_file = config_dir.parent / "config.yaml"
        self.skipped_providers = []  # Track providers skipped due to missing API keys
        self.provider_status = {}  # Track status of all providers

    def load_yaml(self, file_path: Path) -> Dict:
        """Load YAML file"""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                return yaml.safe_load(f) or {}
        except FileNotFoundError:
            print(f"ERROR: File not found: {file_path}")
            sys.exit(1)
        except yaml.YAMLError as e:
            print(f"ERROR: YAML parse error in {file_path}: {e}")
            sys.exit(1)

    def check_api_key(self, api_key_env: str) -> bool:
        """Check if API key environment variable is set and not empty"""
        if not api_key_env:
            return False

        # Get the value from environment
        api_key_value = os.environ.get(api_key_env, "").strip()

        # Check if it's not empty and not a placeholder
        if not api_key_value:
            return False

        # Check for common placeholder patterns
        placeholders = ["XXXXX", "your-key", "sk-XXXXX", "changeme", "TODO"]
        if any(placeholder.lower() in api_key_value.lower() for placeholder in placeholders):
            return False

        return True

    def get_enabled_providers(self) -> List[tuple]:
        """Get list of enabled providers with their config files"""
        enabled_config = self.load_yaml(self.enabled_file)
        providers = enabled_config.get('providers', {})

        enabled = []
        for provider_name, provider_config in providers.items():
            if provider_config.get('enabled', False):
                config_file = provider_config.get('config_file')
                if config_file:
                    enabled.append((provider_name, config_file))

        return enabled

    def get_provider_info(self, config_file: str) -> Tuple[int, Optional[str]]:
        """Get provider model count and error reason if any"""
        provider_path = self.config_dir / config_file

        if not provider_path.exists():
            return (0, "Config file not found")

        try:
            provider_config = self.load_yaml(provider_path)
            models = provider_config.get('models', [])
            return (len(models), None)
        except:
            return (0, "Failed to load config")

    def load_provider_config(self, provider_name: str, config_file: str, is_enabled: bool = True) -> List[Dict]:
        """Load provider config and extract models (only if API key is available)"""
        provider_path = self.config_dir / config_file

        if not provider_path.exists():
            print(f"WARNING: Config file not found for {provider_name}: {provider_path}")
            self.provider_status[provider_name] = {
                'enabled': is_enabled,
                'loaded': False,
                'model_count': 0,
                'reason': 'Config file not found'
            }
            return []

        provider_config = self.load_yaml(provider_path)

        # Check API key availability
        provider_info = provider_config.get('provider', {})
        api_key_env = provider_info.get('api_key_env')
        api_key_required = provider_info.get('api_key_required', True)  # Default: required

        # If API key is explicitly marked as not required, skip validation
        if not api_key_required or not api_key_env:
            # API key is optional (e.g., local servers like Ollama)
            print(f"[OK] Loaded {provider_name}: {len(provider_config.get('models', []))} models (no API key required)")
            models = provider_config.get('models', [])
            self.provider_status[provider_name] = {
                'enabled': is_enabled,
                'loaded': True,
                'model_count': len(models),
                'reason': None
            }
            return models

        # Check if API key is actually set in environment
        if not self.check_api_key(api_key_env):
            print(f"[SKIP] {provider_name}: API key {api_key_env} not set or invalid")
            self.skipped_providers.append((provider_name, f"API key {api_key_env} not available"))
            self.provider_status[provider_name] = {
                'enabled': is_enabled,
                'loaded': False,
                'model_count': len(provider_config.get('models', [])),
                'reason': 'API key not set'
            }
            return []

        # Special check for providers that need secret key (e.g., Baidu)
        secret_key_env = provider_info.get('secret_key_env')
        if secret_key_env and not self.check_api_key(secret_key_env):
            print(f"[SKIP] {provider_name}: Secret key {secret_key_env} not set or invalid")
            self.skipped_providers.append((provider_name, f"Secret key {secret_key_env} not available"))
            self.provider_status[provider_name] = {
                'enabled': is_enabled,
                'loaded': False,
                'model_count': len(provider_config.get('models', [])),
                'reason': 'Secret key not set'
            }
            return []

        models = provider_config.get('models', [])
        print(f"[OK] Loaded {provider_name}: {len(models)} models")
        self.provider_status[provider_name] = {
            'enabled': is_enabled,
            'loaded': True,
            'model_count': len(models),
            'reason': None
        }
        return models

    def build_model_list(self) -> List[Dict]:
        """Build complete model list from enabled providers"""
        all_models = []

        # Get all providers to track disabled ones too
        all_providers = self.get_all_providers()
        enabled_providers = self.get_enabled_providers()

        if not enabled_providers:
            print("WARNING: No providers enabled in enabled.yaml")
            return []

        print(f"\nBuilding config from {len(enabled_providers)} enabled providers:")

        # Track disabled providers
        for provider_name, provider_config in all_providers.items():
            if not provider_config.get('enabled', False):
                config_file = provider_config.get('config_file', '')
                model_count, _ = self.get_provider_info(config_file) if config_file else (0, None)
                self.provider_status[provider_name] = {
                    'enabled': False,
                    'loaded': False,
                    'model_count': model_count,
                    'reason': 'Disabled'
                }

        # Load enabled providers
        for provider_name, config_file in enabled_providers:
            models = self.load_provider_config(provider_name, config_file, is_enabled=True)
            all_models.extend(models)

        return all_models

    def build_config(self) -> Dict:
        """Build complete LiteLLM config"""
        # Load common settings
        settings = self.load_yaml(self.settings_file)

        # Build model list from enabled providers
        model_list = self.build_model_list()

        # Combine into final config
        final_config = {
            'model_list': model_list,
            **settings  # Merge litellm_settings, general_settings, router_settings
        }

        return final_config

    def write_config(self, config: Dict):
        """Write final config to output file"""
        try:
            with open(self.output_file, 'w', encoding='utf-8') as f:
                # Add header comment
                f.write("# LiteLLM Proxy Server Configuration\n")
                f.write("# Auto-generated from config/build_config.py\n")
                f.write("# DO NOT EDIT MANUALLY - Changes will be overwritten\n")
                f.write("#\n")
                f.write("# To modify:\n")
                f.write("#   1. Edit config/enabled.yaml to enable/disable providers\n")
                f.write("#   2. Edit config/providers/*.yaml to modify models\n")
                f.write("#   3. Run: python config/build_config.py\n")
                f.write("#\n\n")

                # Write YAML
                yaml.dump(config, f,
                         default_flow_style=False,
                         allow_unicode=True,
                         sort_keys=False)

            print(f"\n[SUCCESS] Config generated: {self.output_file}")
            print(f"          Total models: {len(config.get('model_list', []))}")

        except Exception as e:
            print(f"ERROR: Error writing config: {e}")
            sys.exit(1)

    def get_all_providers(self) -> Dict[str, Dict]:
        """Get all providers from enabled.yaml"""
        enabled_config = self.load_yaml(self.enabled_file)
        return enabled_config.get('providers', {})

    def show_status(self):
        """Show status of all providers"""
        print("Provider Status")
        print("=" * 70)

        all_providers = self.get_all_providers()

        # Collect status for all providers
        active_providers = []
        inactive_providers = []

        for provider_name, provider_config in all_providers.items():
            config_file = provider_config.get('config_file')
            is_enabled = provider_config.get('enabled', False)

            if not config_file:
                inactive_providers.append((provider_name, 0, "No config file specified"))
                continue

            # Get model count
            model_count, error = self.get_provider_info(config_file)

            if not is_enabled:
                inactive_providers.append((provider_name, model_count, "Disabled in enabled.yaml"))
                continue

            # Check API key
            provider_path = self.config_dir / config_file
            if provider_path.exists():
                provider_yaml = self.load_yaml(provider_path)
                provider_info = provider_yaml.get('provider', {})
                api_key_env = provider_info.get('api_key_env')
                api_key_required = provider_info.get('api_key_required', True)

                # If API key is not required (local servers)
                if not api_key_required or not api_key_env:
                    active_providers.append((provider_name, model_count))
                elif api_key_env and self.check_api_key(api_key_env):
                    # Check secret key if needed
                    secret_key_env = provider_info.get('secret_key_env')
                    if secret_key_env and not self.check_api_key(secret_key_env):
                        inactive_providers.append((provider_name, model_count, "Secret key not set"))
                    else:
                        active_providers.append((provider_name, model_count))
                else:
                    inactive_providers.append((provider_name, model_count, "API key not set"))
            else:
                inactive_providers.append((provider_name, 0, "Config file not found"))

        # Print active providers
        if active_providers:
            total_models = sum(count for _, count in active_providers)
            print(f"\nACTIVE ({len(active_providers)} providers, {total_models} models):")
            for provider_name, model_count in active_providers:
                print(f"  OK {provider_name:20} [{model_count:2} models]  API: OK")
        else:
            print("\nACTIVE (0 providers):")
            print("  (none)")

        # Print inactive providers
        if inactive_providers:
            print(f"\nINACTIVE ({len(inactive_providers)} providers):")
            for provider_name, model_count, reason in inactive_providers:
                if model_count > 0:
                    print(f"  -- {provider_name:20} [{model_count:2} models]  Reason: {reason}")
                else:
                    print(f"  -- {provider_name:20} [   N/A   ]  Reason: {reason}")

        print("\n" + "=" * 70)
        print(f"Total: {len(all_providers)} providers configured")
        print("\nTo activate a provider:")
        print("  1. Set API key in .env file")
        print("  2. Set enabled: true in config/enabled.yaml")
        print("  3. Run: python config/build_config.py")

    def update_enabled_yaml_comments(self):
        """Update enabled.yaml with status comments"""
        try:
            # Read the file as text to preserve structure
            with open(self.enabled_file, 'r', encoding='utf-8') as f:
                lines = f.readlines()

            # Track current provider context
            current_provider = None
            updated_lines = []

            for line in lines:
                # Detect provider name line (e.g., "  anthropic:")
                is_provider_line = False
                for provider_name in self.provider_status.keys():
                    if f"  {provider_name}:" in line and "config_file:" not in line and "description:" not in line:
                        current_provider = provider_name
                        is_provider_line = True
                        break

                # If this is an enabled: line and we have a current provider
                if "enabled:" in line and current_provider and current_provider in self.provider_status:
                    status = self.provider_status[current_provider]

                    # Remove existing comment
                    base_line = line.split('#')[0].rstrip()

                    # Add new comment based on status
                    if status['loaded']:
                        # Successfully loaded and active
                        comment = f"# OK ACTIVE ({status['model_count']} models loaded)"
                        updated_lines.append(f"{base_line}     {comment}\n")
                    elif not status['enabled'] and status['reason'] == 'Disabled':
                        # Explicitly disabled by user
                        if status['model_count'] > 0:
                            comment = f"# -- Available ({status['model_count']} models)"
                        else:
                            comment = f"# -- Config not available"
                        updated_lines.append(f"{base_line}  {comment}\n")
                    else:
                        # Enabled but failed to load (API key missing, etc.)
                        comment = f"# !! Skipped ({status['reason']})"
                        updated_lines.append(f"{base_line}   {comment}\n")
                else:
                    # Keep the line as is
                    updated_lines.append(line)

            # Write back
            with open(self.enabled_file, 'w', encoding='utf-8') as f:
                f.writelines(updated_lines)

            print(f"[INFO] Updated status comments in {self.enabled_file}")

        except Exception as e:
            print(f"WARNING: Could not update enabled.yaml comments: {e}")

    def run(self):
        """Main build process"""
        print("LiteLLM Config Builder")
        print("=" * 50)

        config = self.build_config()
        self.write_config(config)

        # Update enabled.yaml with status comments
        self.update_enabled_yaml_comments()

        # Show skipped providers summary
        if self.skipped_providers:
            print("\n" + "=" * 50)
            print("Skipped Providers (API keys not available):")
            for provider_name, reason in self.skipped_providers:
                print(f"  - {provider_name}: {reason}")
            print("\nTo enable these providers:")
            print("  1. Set the required API keys in .env file")
            print("  2. Run: python config/build_config.py")

        print("\n" + "=" * 50)
        print("Build complete!")


def main():
    # Parse command line arguments
    parser = argparse.ArgumentParser(
        description='LiteLLM Config Builder - Generate config.yaml from provider configs'
    )
    parser.add_argument(
        '--status',
        action='store_true',
        help='Show status of all providers without building config'
    )
    args = parser.parse_args()

    # Get config directory
    script_dir = Path(__file__).parent
    builder = ConfigBuilder(script_dir)

    if args.status:
        # Just show status
        builder.show_status()
    else:
        # Build config
        builder.run()


if __name__ == "__main__":
    main()
