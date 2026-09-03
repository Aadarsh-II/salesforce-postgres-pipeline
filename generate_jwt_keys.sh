#!/usr/bin/env bash
set -e

KEY_FILE="server.key"
CERT_FILE="server.crt"

echo "=== Generating RSA Keypair for Salesforce JWT Bearer Flow ==="

if [ -f "$KEY_FILE" ]; then
    echo "Warning: $KEY_FILE already exists. Keeping existing key to prevent overwriting."
    exit 0
fi

# Generate 2048-bit private key and self-signed certificate (valid for 365 days)
openssl req -x509 -sha256 -nodes -days 365 -newkey rsa:2048 \
    -keyout "$KEY_FILE" \
    -out "$CERT_FILE" \
    -subj "/C=US/ST=State/L=City/O=DataEngineering/CN=salesforce-pipeline"

chmod 600 "$KEY_FILE"

echo "Generated files:"
echo " - $KEY_FILE  (Private key - keep secure, used by pipeline)"
echo " - $CERT_FILE (Public certificate - upload to Salesforce Connected App)"
echo ""
echo "Steps in Salesforce:"
echo " 1. In Setup -> App Manager -> Edit Connected App"
echo " 2. Check 'Use digital signatures' and upload $CERT_FILE"
echo " 3. Save Connected App and set AUTH_METHOD=jwt in your .env"
