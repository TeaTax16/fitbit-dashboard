#!/bin/sh
# Copy the dashboard to the server. Safe to re-run after design changes:
# code is updated, but the server's own sign-in, data, Hevy exports and .env are never overwritten.
#   ./deploy.sh root@tower.local
set -eu
HOST="${1:?usage: ./deploy.sh root@your-server}"
DEST="${2:-/mnt/user/appdata/health-dashboard}"
cd "$(dirname "$0")"
SOCK=${HD_SOCK:-$(mktemp -d /tmp/hd.XXXXXX)}   # setup-autoupdate.sh shares its connection
SSH="ssh -o ControlMaster=auto -o ControlPersist=60 -o ControlPath=$SOCK/s"
export RSYNC_RSH="$SSH"
[ -n "${HD_SOCK:-}" ] || trap '$SSH -O exit "$HOST" 2>/dev/null || true; rm -rf "$SOCK"' EXIT
STATE="token.json settings.json client_secret.json data.json coverage.txt dashboard_data.json .env"
$SSH "$HOST" "mkdir -p '$DEST/hevy' '$DEST/sources' '$DEST/tailscale'"
rsync -rtv --exclude .venv --exclude __pycache__ --exclude raw --exclude build --exclude .private-words --exclude .deployed --exclude '.git' --exclude '.DS_Store' \
  $(for f in $STATE; do printf -- "--exclude %s " "$f"; done) --exclude 'hevy/*.csv' ./ "$HOST:$DEST/"
rsync -rtv --ignore-existing $(for f in $STATE; do [ -e "$f" ] && printf "%s " "$f"; done) "$HOST:$DEST/"
rsync -rtv --ignore-existing hevy/ "$HOST:$DEST/hevy/"
$SSH "$HOST" "cd '$DEST' && { [ -e .env ] || cp .env.example .env; } && chown -R 99:100 . && chmod 600 .env && { chmod 600 token.json client_secret.json 2>/dev/null || true; }"
echo "Copied to $HOST:$DEST"
$SSH "$HOST" "docker restart health-dashboard 2>/dev/null || echo 'First time? Now run: docker compose up -d --build'"
