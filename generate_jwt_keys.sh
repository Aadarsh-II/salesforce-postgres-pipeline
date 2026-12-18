#!/usr/bin/env bash
set -e

umask 077
KEY_DIR="${SALESFORCE_KEY_DIR:-$HOME/.config/salesforce-pipeline}"
mkdir -p "$KEY_DIR"
KEY_FILE="$KEY_DIR/server.key"
CERT_FILE="$KEY_DIR/server.crt"

echo "=== Generating RSA Keypair for Salesforce JWT Bearer Flow ==="

if [ -e "$KEY_FILE" ] || [ -e "$CERT_FILE" ]; then
    echo "Existing key or certificate in $KEY_DIR. Keeping both files unchanged."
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
