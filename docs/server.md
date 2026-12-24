# Run it on a home server

This puts HealthGrid on a server at home, reachable from your own devices through [Tailscale](https://tailscale.com) and from nowhere else. The steps are for Unraid; other Docker hosts should work with different paths in `docker-compose.yml` and `deploy.sh`.

Two containers run side by side: Tailscale, and the dashboard behind it. No port is opened on your home network or the internet, and only the Tailscale logins you list can open the page.

## First time

Get it working on your own computer first ([setup.md](setup.md)), so your Google sign-in is copied across.

1. In the Tailscale admin console, under **DNS**, turn on **MagicDNS** and **HTTPS Certificates**. Note your tailnet name (`something.ts.net`).
2. On Unraid, install **Compose Manager Plus** and turn on SSH under **Settings > Management Access**.
3. From this folder on your computer, copy everything over:
   ```bash
   ./deploy.sh root@your-server
   ```
4. On the server, fill in your address and Tailscale login:
   ```bash
   cd /mnt/user/appdata/health-dashboard && nano .env
   ```
5. Start it:
   ```bash
   docker compose up -d --build
   ```
6. Approve the new device. The login link lasts one minute, then a new one is printed:
   ```bash
   docker compose logs -f tailscale | grep "https://login"
   ```
7. Restart the dashboard so it uses the approved connection:
   ```bash
   docker compose restart dashboard
   ```
8. In the admin console, open the menu next to `health` and choose **Disable key expiry**.

Your dashboard is now at `https://health.<your-tailnet>.ts.net` on any device signed in to your tailnet.

## Automatic updates (optional)

The server can follow the `main` branch of **your own copy** of this repo. Fork it, clone your fork, sign in with the [GitHub CLI](https://cli.github.com), then run:

```bash
./setup-autoupdate.sh root@your-server
```

It checks every 5 minutes. New code is tried first, and if it doesn't load, the running version stays. The server gets a key that can only read that one repo.

Whatever reaches `main` runs on your server, so only merge what you trust. Changes to `Dockerfile`, `requirements.txt` or `docker-compose.yml` also need `docker compose up -d --build` on the server.

## Day to day

| | |
|---|---|
| Weekly Google sign-in | Press **Sign in to Google**, approve, then copy the address of the page that fails to load and paste it back |
| See what the updater is doing | `docker logs health-updater` |
| Check for updates now | `docker restart health-updater` |
| Page stopped loading after a Tailscale update | `docker restart health-dashboard` |
| Try something without pushing it | `./deploy.sh root@your-server` (the next push replaces it) |

Updates never touch your sign-in, data, Hevy files, `profile.json` or `.env`.

## What isn't in Settings

Your address and who may open the page (`DASH_URL` and `ALLOWED_USERS`) stay in `.env` on the server on purpose. They're the lock on the door, so they can't be changed from inside the room.

## Don't change these

- **Don't add a `ports:` section, and don't switch Tailscale to userspace mode.** The owner check relies on a header that only `tailscale serve` can set. Either change could let someone reach the dashboard directly and fake it.
- **Don't leave `ALLOWED_USERS` empty.** The dashboard refuses to start without it.
