#!/usr/bin/env bash
# One-time setup of a fresh Ubuntu 24.04 droplet for PuckIQ (D24). Run as root on the droplet:
#
#   git clone https://github.com/A71as/SkateIQ.git /opt/puckiq && cd /opt/puckiq && git checkout <branch>
#   bash infra/bootstrap-droplet.sh
#
# Installs Docker and Compose from Ubuntu's own packages, opens SSH/80/443 only, adds swap on small droplets and
# creates .env with random internal secrets. It does not start anything: fill in .env first (see the runbook).
set -euo pipefail
cd "$(dirname "$0")/.."

apt-get update
apt-get install -y docker.io docker-compose-v2 git ufw python3
systemctl enable --now docker

# Firewall: SSH and the web. Docker publishes only Caddy's 80/443 publicly; everything else binds 127.0.0.1.
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

# DuckDB's dbt build and xG scoring peak above 4 GB: give small droplets 4 GB of swap (once).
if [ "$(awk '/MemTotal/ {print int($2/1024/1024)}' /proc/meminfo)" -lt 7 ] && ! swapon --show | grep -q /swapfile; then
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

if [ ! -f .env ]; then
  python3 scripts/make_env.py      # random internal secrets, written to .env and never printed
  chmod 600 .env
fi
echo "Now edit .env: PUCKIQ_DOMAIN, PUCKIQ_LAKE_URL, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY (and DISCORD_WEBHOOK_URL)."
echo "Then: bash infra/first-boot.sh"
