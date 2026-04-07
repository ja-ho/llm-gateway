#!/usr/bin/env python3
"""
API Key Hashing Utility
Generates SHA-256 hash for storing API keys securely in the database.
"""

import hashlib
import sys


def hash_api_key(api_key: str) -> str:
    """Generate SHA-256 hash of API key."""
    return hashlib.sha256(api_key.encode()).hexdigest()


def main():
    if len(sys.argv) < 2:
        print("Usage: python hash_api_key.py <api_key>")
        print("\nExample:")
        print("  python hash_api_key.py test-api-key-12345")
        sys.exit(1)

    api_key = sys.argv[1]
    hashed = hash_api_key(api_key)

    print("=" * 60)
    print("API Key Hash Generator")
    print("=" * 60)
    print(f"\nOriginal API Key: {api_key}")
    print(f"SHA-256 Hash:     {hashed}")
    print("\n" + "=" * 60)
    print("SQL Insert Command:")
    print("=" * 60)
    print(f"""
INSERT INTO users (username, team_id, api_key_hash, policy_id, is_active)
VALUES (
    'your_username',
    NULL,  -- or team UUID
    '{hashed}',
    1,     -- policy ID
    TRUE
);
""")
    print("=" * 60)


if __name__ == "__main__":
    main()
