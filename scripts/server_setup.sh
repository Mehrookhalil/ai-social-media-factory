#!/usr/bin/env bash
# One-time setup of the live server (Ubuntu 22.04/24.04, Arm or x86, e.g. an Oracle Cloud Always Free VM).
#   bash scripts/server_setup.sh bodyscribe.duckdns.org
# Safe to run again: it keeps an existing .env (your secrets) and only starts what is missing.
set -euo pipefail
cd "$(dirname "$0")/.."

DOMAIN="${1:-}"
if [ -z "$DOMAIN" ]; then
  echo "Usage: bash scripts/server_setup.sh <your domain>   e.g. bodyscribe.duckdns.org"; exit 1
fi
MODEL="${OLLAMA_MODEL:-llama3.2:latest}"
COMPOSE="sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml"

step() { printf '\n==> %s\n' "$*"; }

step "Installing Docker (skipped if already installed)"
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sudo sh
fi
sudo systemctl enable --now docker >/dev/null

step "Opening web ports 80 and 443 in this server's own firewall"
# Oracle's Ubuntu images ship iptables rules that reject everything except SSH: add ours above that REJECT rule.
if ! dpkg -s iptables-persistent >/dev/null 2>&1; then
  echo iptables-persistent iptables-persistent/autosave_v4 boolean true | sudo debconf-set-selections
  echo iptables-persistent iptables-persistent/autosave_v6 boolean true | sudo debconf-set-selections
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y iptables-persistent >/dev/null
fi
REJECT_AT="$(sudo iptables -L INPUT --line-numbers -n | awk '$2=="REJECT"{print $1; exit}')"
for port in 80 443; do
  for proto in tcp udp; do
    [ "$port" = 80 ] && [ "$proto" = udp ] && continue
    sudo iptables -C INPUT -p "$proto" --dport "$port" -j ACCEPT 2>/dev/null \
      || sudo iptables -I INPUT "${REJECT_AT:-1}" -p "$proto" --dport "$port" -j ACCEPT
  done
done
if command -v netfilter-persistent >/dev/null 2>&1; then sudo netfilter-persistent save >/dev/null; fi
if command -v ufw >/dev/null 2>&1 && sudo ufw status | grep -q "Status: active"; then
  sudo ufw allow 80/tcp >/dev/null; sudo ufw allow 443 >/dev/null
fi

step "Adding 4 GB of swap (helps the first build on small servers)"
if [ "$(swapon --show --noheadings | wc -l)" = 0 ]; then
  sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile >/dev/null && sudo swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

step "Checking that $DOMAIN points at this server"
MY_IP="$(curl -fsS4 https://api.ipify.org || true)"
DNS_IP="$(getent ahostsv4 "$DOMAIN" | awk 'NR==1{print $1}' || true)"
if [ -n "$MY_IP" ] && [ "$MY_IP" != "$DNS_IP" ]; then
  echo "WARNING: $DOMAIN points at '${DNS_IP:-nothing}', but this server is $MY_IP."
  echo "Fix the address at your DNS provider (DuckDNS: paste $MY_IP into 'current ip' and press update ip)."
  echo "The https certificate is only issued once they match. Continuing anyway."
else
  echo "OK: $DOMAIN -> $MY_IP"
fi

step "Creating .env with fresh secrets (kept if it already exists)"
if [ ! -f .env ]; then
  python3 scripts/generate_env.py --domain "$DOMAIN"
else
  echo ".env already exists, keeping it."
  grep -q "^DOMAIN=" .env || echo "DOMAIN=$DOMAIN" >> .env
fi

step "Building and starting the factory (the first build takes 10-20 minutes)"
$COMPOSE up -d --build

step "Downloading the free AI writing model ($MODEL, about 2 GB)"
$COMPOSE exec -T ollama ollama pull "$MODEL"

step "Done"
echo "Open https://$DOMAIN and create your account straight away: the first account becomes the owner,"
echo "and sign-up is closed to everyone else afterwards (ALLOW_REGISTRATION=false in .env)."
echo "Back up .env somewhere private: without it, connected accounts and saved keys cannot be read."
