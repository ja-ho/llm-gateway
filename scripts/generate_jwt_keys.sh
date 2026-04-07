#!/usr/bin/env bash
#
# Generate RS256 key pair for JWT signing
#
# Usage: ./scripts/generate_jwt_keys.sh [output_dir]
#

set -e

OUTPUT_DIR="${1:-keys}"

echo "🔐 Generating RS256 JWT key pair..."
echo "Output directory: $OUTPUT_DIR"

# Create keys directory
mkdir -p "$OUTPUT_DIR"

# Generate private key (4096-bit RSA)
openssl genrsa -out "$OUTPUT_DIR/jwt-private.pem" 4096
echo "✅ Private key generated: $OUTPUT_DIR/jwt-private.pem"

# Generate public key from private key
openssl rsa -in "$OUTPUT_DIR/jwt-private.pem" -pubout -out "$OUTPUT_DIR/jwt-public.pem"
echo "✅ Public key generated: $OUTPUT_DIR/jwt-public.pem"

# Set secure permissions
chmod 600 "$OUTPUT_DIR/jwt-private.pem"
chmod 644 "$OUTPUT_DIR/jwt-public.pem"
echo "✅ Permissions set (private: 600, public: 644)"

# Generate JWKS (JSON Web Key Set) for public key distribution
echo ""
echo "📝 Generating JWKS (JSON Web Key Set)..."

# Extract modulus and exponent for JWKS
OUTPUT_DIR="$OUTPUT_DIR" python3 << 'EOF'
import json
import base64
import os
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.backends import default_backend

# Get output directory from environment
output_dir = os.environ.get('OUTPUT_DIR', 'keys')

# Load public key
with open(f"{output_dir}/jwt-public.pem", "rb") as f:
    public_key = serialization.load_pem_public_key(f.read(), backend=default_backend())

# Get public numbers
public_numbers = public_key.public_numbers()

# Convert to base64url (JWT format)
def int_to_base64url(n):
    byte_length = (n.bit_length() + 7) // 8
    n_bytes = n.to_bytes(byte_length, byteorder='big')
    return base64.urlsafe_b64encode(n_bytes).rstrip(b'=').decode('ascii')

n_b64 = int_to_base64url(public_numbers.n)
e_b64 = int_to_base64url(public_numbers.e)

# Create JWKS
jwks = {
    "keys": [
        {
            "kty": "RSA",
            "use": "sig",
            "kid": "llm-gateway-2024",
            "alg": "RS256",
            "n": n_b64,
            "e": e_b64
        }
    ]
}

# Save JWKS
with open(f"{output_dir}/jwks.json", "w") as f:
    json.dump(jwks, f, indent=2)

print(f"✅ JWKS generated: {output_dir}/jwks.json")
EOF

echo ""
echo "🎉 JWT key pair generation complete!"
echo ""
echo "Next steps:"
echo "1. Copy keys to secure location:"
echo "   cp $OUTPUT_DIR/jwt-private.pem /secure/path/"
echo ""
echo "2. Update environment variables:"
echo "   export JWT_PRIVATE_KEY_PATH=/secure/path/jwt-private.pem"
echo "   export JWT_JWKS_URL=https://your-sso-service.com/.well-known/jwks.json"
echo ""
echo "3. Serve JWKS publicly (for Proxy verification):"
echo "   curl https://your-sso-service.com/.well-known/jwks.json"
echo ""
echo "⚠️  SECURITY WARNINGS:"
echo "   - NEVER commit jwt-private.pem to version control"
echo "   - Store private key in secret manager (AWS Secrets Manager, HashiCorp Vault, etc.)"
echo "   - Rotate keys regularly (every 90-180 days)"
echo "   - Use different keys for prod/staging/dev environments"
