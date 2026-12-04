#!/usr/bin/env bash
# One-time setup of a fresh Ubuntu 24.04 server for YunoPuck (D24, D25). The EC2 server's user data runs it at first
# launch (infra/aws/server.yml); by hand it is, as root:
#
#   git clone https://github.com/A71as/SkateIQ.git /opt/yunopuck && cd /opt/yunopuck && git checkout <branch>
#   YUNOPUCK_LAKE_URL=s3://bucket/prefix bash infra/bootstrap-server.sh
#
# Installs Docker and Compose from Ubuntu's own packages, opens 80/443 in the host firewall, adds swap on small
# servers and creates .env with random internal secrets (and the lake URL, when given). It does not start anything:
# the domain is still yours to fill in (docs/aws-setup-guide.md).
set -euo pipefail
cd "$(dirname "$0")/.."

apt-get update
apt-get install -y docker.io docker-compose-v2 git ufw python3
systemctl enable --now docker

# Host firewall, behind the AWS security group (which opens only 80/443). Docker publishes only Caddy's 80/443;
# everything else binds 127.0.0.1. A shell comes through Session Manager, which needs no inbound port.
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

# DuckDB's dbt build and xG scoring peak above 4 GB: give small servers 4 GB of swap (once).
if [ "$(awk '/MemTotal/ {print int($2/1024/1024)}' /proc/meminfo)" -lt 7 ] && ! swapon --show | grep -q /swapfile; then
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

if [ ! -f .env ]; then
  python3 scripts/make_env.py      # random internal secrets, written to .env and never printed
  chmod 600 .env
fi
if [ -n "${YUNOPUCK_LAKE_URL:-}" ]; then
  sed -i "s|^YUNOPUCK_LAKE_URL=.*|YUNOPUCK_LAKE_URL=${YUNOPUCK_LAKE_URL}|" .env
fi
echo "Now edit .env: YUNOPUCK_DOMAIN (and DISCORD_WEBHOOK_URL), and YUNOPUCK_LAKE_URL if it is still empty."
echo "Then: bash infra/first-boot.sh"
