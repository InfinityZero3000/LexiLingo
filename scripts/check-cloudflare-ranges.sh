#!/usr/bin/env bash
# Every copy of Cloudflare's address list must match the published one. A range missing from the edge vhost
# cuts off the visitors who arrive through it, and the uptime probe may not be one of them.
# Without --live the copies are only compared with each other (no network).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

EDGE=deploy/lxd/edge-vhost.example.conf
GATEWAY=gateway/nginx/templates/default.conf.template
WAF=gateway/cloudflare/waf-rules.md

v4() { grep -oE '[0-9]{1,3}(\.[0-9]{1,3}){3}/[0-9]+' | sort; }
fail=0
same() {
  if [[ -n "$2" && "$2" == "$3" ]]; then echo "ok   $1"; return; fi
  echo "FAIL $1"; diff <(echo "$2") <(echo "$3") || true
  fail=1
}

edge_v4="$(sed -n '/^geo /,/^}/p' "${EDGE}" | v4)"
edge_v6="$(sed -n '/^geo /,/^}/p' "${EDGE}" | grep -oE '[0-9a-f]+:[0-9a-f:]+/[0-9]+' | sort)"
# The gateway lists the ranges in both server blocks.
same "gateway template" "$(printf '%s\n' "${edge_v4}" "${edge_v4}" | sort)" "$(grep 'set_real_ip_from [0-9]' "${GATEWAY}" | v4)"
same "UFW example in waf-rules.md" "${edge_v4}" "$(sed -n '/^for ip in/,/; do$/p' "${WAF}" | v4)"

if [[ "${1:-}" == --live ]]; then
  live_v4="$(curl -fsS --retry 3 -m 20 https://www.cloudflare.com/ips-v4)"
  live_v6="$(curl -fsS --retry 3 -m 20 https://www.cloudflare.com/ips-v6)"
  same "published IPv4 ranges" "${edge_v4}" "$(sort <<<"${live_v4}")"
  same "published IPv6 ranges" "${edge_v6}" "$(sort <<<"${live_v6}")"
fi
exit "${fail}"
