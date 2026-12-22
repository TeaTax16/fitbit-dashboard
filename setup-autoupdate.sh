#!/bin/sh
# One-time setup: make the server follow the main branch of this repo on GitHub.
#   ./setup-autoupdate.sh root@tower
# It makes a key on the server that can only READ this one repo, adds it to GitHub, copies the current
# code over, and starts the updater. Safe to run again.
set -eu
HOST="${1:?usage: ./setup-autoupdate.sh root@your-server}"
DEST="${2:-/mnt/user/appdata/health-dashboard}"
KEYS="$DEST-updater"
cd "$(dirname "$0")"
REPO=$(gh repo view --json nameWithOwner -q .nameWithOwner)
HOSTKEYS=$(gh api meta -q '.ssh_keys[] | "github.com " + .')
HD_SOCK=$(mktemp -d /tmp/hd.XXXXXX); export HD_SOCK
SSH="ssh -o ControlMaster=auto -o ControlPersist=120 -o ControlPath=$HD_SOCK/s"
trap '$SSH -O exit "$HOST" 2>/dev/null || true; rm -rf "$HD_SOCK"' EXIT

$SSH "$HOST" true   # asks for the password once; everything below reuses the connection
echo "1/4 Making a read-only key on the server"
PUB=$($SSH "$HOST" "mkdir -p '$KEYS' && cd '$KEYS' && { [ -e deploy_key ] || ssh-keygen -q -t ed25519 -N '' -C health-dashboard-updater -f deploy_key; } && cat deploy_key.pub")
printf '%s\n' "$HOSTKEYS" | $SSH "$HOST" "cat > '$KEYS/known_hosts' && chown -R 99:100 '$KEYS' && chmod 700 '$KEYS' && chmod 600 '$KEYS/deploy_key'"

echo "2/4 Letting that key read $REPO"
if gh repo deploy-key list -R "$REPO" | grep -qF "$(echo "$PUB" | cut -d' ' -f2)"; then echo "already added"
else printf '%s\n' "$PUB" | gh repo deploy-key add - -R "$REPO" --title "Server updater (read-only)"; fi

echo "3/4 Copying the current code"
./deploy.sh "$HOST" "$DEST" > /dev/null

echo "4/4 Starting the updater"
$SSH "$HOST" "cd '$DEST' && sed -i '/^COMPOSE_PROFILES=/d;/^UPDATE_REPO=/d' .env && printf 'COMPOSE_PROFILES=autoupdate\nUPDATE_REPO=git@github.com:$REPO.git\n' >> .env && docker compose build -q && docker compose run --rm --no-deps -T updater python update.py --once && docker compose up -d && docker compose ps --format '{{.Name}}: {{.Status}}' && docker compose logs --no-log-prefix --tail 3 updater && echo \"running commit: \$(cat .deployed)\""
echo "Done. The server now follows main."
