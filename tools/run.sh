#!/usr/bin/env bash
# Jalan lokal/dev (VM). Produksi: systemd --user noir-company.service di STB,
# lihat docs/deploy.md.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p logs data
if [ -f ~/.config/noir-company/lane-key ]; then
  export NC_LANE_KEY="$(cat ~/.config/noir-company/lane-key)"
fi
setsid python3 server.py < /dev/null >> logs/server.log 2>&1 &
echo "Noir Company jalan, log di logs/server.log"
