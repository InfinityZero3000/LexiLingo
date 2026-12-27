#!/usr/bin/env bash
# The gateway config is rendered the way docker-compose renders it (GATEWAY_TLS=off, as on prod
# behind the edge proxy) and checked with `nginx -t`, then its security headers are read back.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
IMAGE="${NGINX_IMAGE:-$(awk '/^  gateway:/{g=1} g && /image:/{print $2; exit}' "$ROOT/docker-compose.yml")}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

docker run --rm \
  --add-host backend-service:127.0.0.1 --add-host ai-service:127.0.0.1 \
  -e GATEWAY_SERVER_NAME=api.lexilingo.me -e GATEWAY_TLS=off -e GATEWAY_TRUSTED_PROXY=10.77.0.1 \
  -v "$ROOT/gateway/nginx/templates:/etc/nginx/templates:ro" \
  -v "$ROOT/gateway/nginx/render-http-only.sh:/etc/nginx/render-http-only.sh:ro" \
  -v "$ROOT/gateway/nginx/snippets:/etc/nginx/snippets:ro" \
  -v "$WORK:/out" \
  "$IMAGE" /bin/sh -c '
    envsubst "\$GATEWAY_SERVER_NAME \$GATEWAY_SSL_CERT_PATH \$GATEWAY_SSL_KEY_PATH" \
      < /etc/nginx/templates/default.conf.template > /etc/nginx/conf.d/default.conf
    /bin/sh /etc/nginx/render-http-only.sh /etc/nginx/conf.d/default.conf
    cp /etc/nginx/conf.d/default.conf /out/default.conf
    nginx -t'

fail=0
check() { if grep -Fq -- "$2" "$3"; then echo "ok   - $1"; else echo "FAIL - $1"; fail=1; fi; }
refuse() { if grep -Fq -- "$2" "$3"; then echo "FAIL - $1"; fail=1; else echo "ok   - $1"; fi; }
SNIP="$ROOT/gateway/nginx/snippets/security-headers.conf"
check "API responses carry a content security policy" 'Content-Security-Policy $api_csp' "$SNIP"
check "a permissions policy" 'Permissions-Policy' "$SNIP"
check "the policy forbids framing and loading" "default-src 'none'; frame-ancestors 'none'" "$WORK/default.conf"
refuse "no plain-http origin gets CORS" 'https?://' "$WORK/default.conf"
check "the learner and admin web apps get CORS" '~^https://(www\.|admin\.)?lexilingo\.me$' "$WORK/default.conf"
exit $fail
