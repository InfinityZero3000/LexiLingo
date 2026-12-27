#!/bin/sh
# Let LXD bridge traffic through Docker FORWARD DROP policy. Scoped to lxdbr0 only.
for rule in "-i lxdbr0 -j ACCEPT" "-o lxdbr0 -j ACCEPT"; do
  iptables -C DOCKER-USER $rule 2>/dev/null || iptables -I DOCKER-USER $rule
done
