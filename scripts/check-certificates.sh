#!/usr/bin/env bash
# Fail when a public certificate is wrong or close to its end, days before anyone would notice.
# Vercel's own certificates sit behind Cloudflare: browsers never see them, so they expired unseen for five
# months in 2026 (docs/operations/PROXY_DNS_SETUP.md, D-035).
#   MIN_DAYS=21 scripts/check-certificates.sh
set -uo pipefail

MIN_DAYS="${MIN_DAYS:-21}"
VERCEL_IP="${VERCEL_IP:-76.76.21.21}"
failed=0

check() {
  local label="$1" address="$2" host="$3" reply cert end
  for _ in 1 2 3; do
    reply="$(openssl s_client -connect "${address}:443" -servername "${host}" -verify_hostname "${host}" </dev/null 2>/dev/null)"
    cert="$(openssl x509 2>/dev/null <<<"${reply}")" && break
    sleep 10
  done
  if [ -z "${cert}" ]; then
    echo "::error::${label} ${host}: no certificate from ${address}"; failed=1; return
  fi
  end="$(openssl x509 -noout -enddate <<<"${cert}")"
  if ! grep -q 'Verify return code: 0 (ok)' <<<"${reply}"; then
    echo "::error::${label} ${host}: not valid ($(grep -m1 'Verify return code' <<<"${reply}" | xargs)), ${end}"; failed=1
  elif ! openssl x509 -noout -checkend "$((MIN_DAYS * 86400))" >/dev/null <<<"${cert}"; then
    echo "::error::${label} ${host}: under ${MIN_DAYS} days left, ${end}. See docs/operations/PROXY_DNS_SETUP.md"; failed=1
  else
    echo "ok   ${label} ${host} ${end}"
  fi
}

for host in lexilingo.me www.lexilingo.me admin.lexilingo.me; do
  check vercel "${VERCEL_IP}" "${host}"
done
for host in lexilingo.me www.lexilingo.me admin.lexilingo.me api.lexilingo.me; do
  check visitors "${host}" "${host}"
done
exit "${failed}"
