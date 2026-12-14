#!/bin/sh
set -eu

SSL_DIR="/etc/nginx/ssl"
HTPASSWD_FILE="/etc/nginx/ssl/.htpasswd"
if [ -n "${BASIC_AUTH_PASS_FILE:-}" ]; then
    [ -r "$BASIC_AUTH_PASS_FILE" ] || { echo "BASIC_AUTH_PASS_FILE no es legible" >&2; exit 78; }
    BASIC_AUTH_PASS=$(cat "$BASIC_AUTH_PASS_FILE")
fi
if [ -z "${BASIC_AUTH_PASS:-}" ]; then
    echo "Configure BASIC_AUTH_PASS para el proxy HTTPS de Compose" >&2
    exit 78
fi

# Instalar openssl si no está presente (Alpine mínimo)
if ! command -v openssl >/dev/null 2>&1; then
    apk add --no-cache openssl >/dev/null 2>&1
fi

# Generar certificado TLS auto-firmado si no existe
if [ ! -f "$SSL_DIR/cert.pem" ] || [ ! -f "$SSL_DIR/key.pem" ]; then
    mkdir -p "$SSL_DIR"
    openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
        -keyout "$SSL_DIR/key.pem" \
        -out "$SSL_DIR/cert.pem" \
        -subj "/C=ES/ST=Madrid/L=Madrid/O=EdgeSecAgent/CN=localhost" 2>/dev/null
    chmod 600 "$SSL_DIR/key.pem"
    echo "TLS certificate generated"
fi

# Use only the operator's current password, including on an existing SSL volume.
tmp=$(mktemp "$SSL_DIR/.htpasswd.XXXXXXXX")
trap 'rm -f -- "$tmp"' EXIT
hash=$(printf '%s\n' "$BASIC_AUTH_PASS" | openssl passwd -apr1 -stdin)
unset BASIC_AUTH_PASS
printf 'admin:%s\n' "$hash" > "$tmp"
chmod 644 "$tmp"
mv -f -- "$tmp" "$HTPASSWD_FILE"
# Asegurar permisos para que nginx worker (no root) pueda leerlo
chmod 644 "$HTPASSWD_FILE" 2>/dev/null || true
chmod 644 "$SSL_DIR/cert.pem" 2>/dev/null || true

exec nginx -g "daemon off;"
