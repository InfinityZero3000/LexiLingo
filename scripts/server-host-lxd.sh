#!/usr/bin/env bash
# Prepares a new host the way ovh-vps is laid out: LXD with a btrfs pool, bridge lxdbr0 10.77.0.1/24,
# the lexilingo profile (fixed IP 10.77.0.10) and container, Docker inside it, and the firewall unit
# that lets lxdbr0 through Docker's FORWARD DROP. Run on the host as root, from a checkout of the repo:
#
#   sudo scripts/server-host-lxd.sh [pool-size]        default 60GiB
#
# Skip it when the new server is a plain VPS: run server-setup.sh on the VPS itself.
# Shared host? Read docs/operations/MULTI_PROJECT_VPS.md first: the firewall step can cut other
# projects off if their Docker networks overlap 10.77.0.0/24.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
POOL_SIZE="${1:-60GiB}"; NAME=lexilingo
[[ $EUID -eq 0 ]] || { echo "run as root" >&2; exit 1; }
log() { printf '\n== %s\n' "$*"; }

log "LXD"
command -v lxc >/dev/null || snap install lxd --channel=5.21/stable
lxc storage show default >/dev/null 2>&1 || lxd init --minimal
# --minimal makes a dir pool; quotas and cheap snapshots need btrfs. Replace it while nothing uses it.
if [[ "$(lxc storage list --format csv | awk -F, '$1=="default"{print $2}')" != btrfs ]]; then
  [[ -z "$(lxc list --format csv -c n)" ]] || { echo "pool 'default' is not btrfs and has containers; fix by hand" >&2; exit 1; }
  lxc profile device remove default root 2>/dev/null || true
  lxc storage delete default
  lxc storage create default btrfs size="${POOL_SIZE}"
  lxc profile device add default root disk path=/ pool=default
fi
lxc network show lxdbr0 >/dev/null 2>&1 || lxc network create lxdbr0 ipv4.address=10.77.0.1/24 ipv4.nat=true ipv6.address=none
lxc profile device show default | grep -q '^eth0:' || lxc profile device add default eth0 nic network=lxdbr0 name=eth0

log "firewall"
if command -v docker >/dev/null; then
  install -m 755 "${REPO}/deploy/host/lxd-docker-fw.sh" /usr/local/sbin/lxd-docker-fw.sh
  install -m 644 "${REPO}/deploy/host/lxd-docker-fw.service" /etc/systemd/system/lxd-docker-fw.service
  systemctl daemon-reload && systemctl enable --now lxd-docker-fw.service
fi
if command -v ufw >/dev/null && ufw status | grep -q '^Status: active'; then
  ufw allow in on lxdbr0; ufw route allow in on lxdbr0; ufw route allow out on lxdbr0
fi

log "container ${NAME}"
lxc profile show "${NAME}" >/dev/null 2>&1 || lxc profile create "${NAME}"
lxc profile edit "${NAME}" < "${REPO}/deploy/lxd/lexilingo.profile.yaml"
if ! lxc info "${NAME}" >/dev/null 2>&1; then
  lxc launch ubuntu:24.04 "${NAME}" -p default -p "${NAME}"
  lxc exec "${NAME}" -- cloud-init status --wait >/dev/null 2>&1 || true
fi
# One a day, kept a day, as on ovh-vps: never more than two. A snapshot pins every image deleted since it was
# taken, so its age sets its size (14 GB after three days of deploys), not how many there are.
lxc config set "${NAME}" snapshots.schedule "0 20 * * *"
lxc config set "${NAME}" snapshots.expiry 1d
lxc exec "${NAME}" -- sh -c 'apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker.io docker-compose-v2 rsync git >/dev/null && systemctl enable --now docker'
lxc exec "${NAME}" -- curl -fsS -o /dev/null -w 'container reaches the internet: %{http_code}\n' https://ghcr.io/v2/ || true
lxc list "${NAME}"
cat <<EOF

Next, from the Mac:  scripts/server-push.sh <this-host> --lxd ${NAME}
Then here:           lxc exec ${NAME} -- bash /root/lexilingo-restore/server-setup.sh --rehearsal
Edge proxy (80/443 on this host) -> http://10.77.0.10: deploy/lxd/edge-vhost.example.conf, PROXY_DNS_SETUP.md
EOF
