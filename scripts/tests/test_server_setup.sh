#!/usr/bin/env bash
# Every unit in deploy/systemd is installed by server-setup.sh, or listed here with the reason it is not.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SETUP="${ROOT}/scripts/server-setup.sh"
fail=0
ok()  { echo "ok   $1"; }
bad() { echo "FAIL $1${2:+: $2}"; fail=1; }

elsewhere() {
  case "$1" in
    lexilingo-host-disk.*) echo "runs on the VPS host, not in the container; printed as a remaining step" ;;
    lexilingo-certbot-renew.*) echo "only for a server that terminates TLS itself with Let's Encrypt" ;;
    lexilingo-research-*) echo "scripts/install-research-campaign.sh, for the length of a study" ;;
  esac
}
eval "$(sed -n '/^UNITS=(/,/)$/p' "${SETUP}")"
for path in "${ROOT}"/deploy/systemd/*.service "${ROOT}"/deploy/systemd/*.timer; do
  unit="$(basename "${path}")"
  if [[ " ${UNITS[*]} " == *" ${unit} "* ]]; then ok "${unit} is installed"
  elif reason="$(elsewhere "${unit}")" && [[ -n "${reason}" ]]; then ok "${unit}: ${reason}"
  else bad "${unit}" "neither installed by server-setup.sh nor listed here with a reason"; fi
done
for unit in "${UNITS[@]}"; do [[ -f "${ROOT}/deploy/systemd/${unit}" ]] || bad "${unit}" "in UNITS but not in deploy/systemd"; done
expect() { if grep -qF -- "$2" "${SETUP}"; then ok "$1"; else bad "$1" "missing: $2"; fi; }
expect "the sentinel is enabled" "systemctl enable --now lexilingo-sentinel.service"
expect "gateway logs are rotated" "/etc/logrotate.d/lexilingo-gateway"
expect "the VPS disk timer is printed as a step" "lexilingo-host-disk.{service,timer}"
expect "fail2ban is printed as a step" "deploy/fail2ban/filter.d"
exit "${fail}"
