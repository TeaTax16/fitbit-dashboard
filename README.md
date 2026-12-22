# Fitbit Air + Hevy dashboard

A private health dashboard built from your own Fitbit Air and Hevy data.

**`index.html` is a demo: open it to look around. Every number in it is made up** by `demo.py`. Your real page is built separately in `build/`, which Git ignores.

Before your first commit in a clone, turn on the check that stops keys and health data being committed:

```bash
git config core.hooksPath .githooks
```

`pull.py` pulls the last 90 days from the Google Health API (your Fitbit Air) and from a Hevy CSV export. It writes:
- `data.json`, which the dashboard's `DATA` object is built from
- `coverage.txt`, a report of what came back

## The dashboard

After a pull, open `build/index.html` in a browser, or use the live version below. It's one self-contained file with six screens: Today, Sleep, Heart, Activity, Body and About. The home screen icon is `icon.svg`; after changing it, run `sips -s format png -z 180 180 icon.svg --out apple-touch-icon.png`. The style is IBM Plex, one yellow accent per screen, and dark or light following your device, with a toggle at the bottom of the rail.

The Activity screen has a **gym tracker**: a GitHub-style grid with one square per day for the calendar year, 1 Jan to 31 Dec. Days still to come are faded, and on a phone the grid scrolls sideways and opens on the current week. It's built only from Hevy workouts, and each square's shade is that day's training volume. Alongside it are sessions this year, sessions this week, your week streak (weeks in a row with at least one session; it can carry over from last year), and this year's longest streak, average per week and favourite day. The pull keeps a full year of Hevy history for this. Fitbit Air sessions count as activities, not workouts.

Every pull rebuilds your page: `render.py` takes the design from `index.html`, swaps the made-up numbers between `/*DATA:START*/` and `/*DATA:END*/` for yours, and saves it as `build/index.html`. Change the design in `index.html` only. For goals or the daily checklist, copy `profile.example.json` to `profile.json`, edit it and run `python render.py`. Checklist items look like `{"label": "8,000 steps", "auto": "steps", "target": 8000}` or `{"label": "Lights out by 11"}`. `auto` can be `steps` or `workout`; leave it out for a box you tick by hand.

`build/index.html` holds your health data. Keep it private: if you ever publish it, the link is readable by anyone who has it.

## Live refresh (recommended way to open it)

```bash
.venv/bin/python serve.py
```

This starts a small server that only this Mac can reach, and opens **http://127.0.0.1:8765**. Every time you load or refresh that page:

1. It shows straight away with the last data and says "syncing…" next to the date.
2. The server runs the same pull as `pull.py` (Google Health plus the newest Hevy CSV) and rewrites `build/index.html`.
3. The page reloads itself when new numbers arrive, usually in about 20 seconds.

There's at most one pull a minute; refreshes in between reuse the last result. When Google's weekly sign-in has expired, the page shows a **Sign in to Google** button instead of hanging. Stop the server with Ctrl+C.

The data can only be as fresh as the last time the Air synced to the Fitbit app, so open the app first if you want the last few hours. Opening `build/index.html` directly still works; it just shows the last pull without refreshing.

For scheduled or unattended runs, `python pull.py --no-browser` exits with a message instead of opening a sign-in window.

## Run it on a server, private to your tailnet

Two containers: Tailscale, and the dashboard behind it. Nothing is published on the home network or the internet, and `ALLOWED_USERS` limits it to your own Tailscale login.

1. Tailscale admin console > DNS: turn on **MagicDNS** and **HTTPS Certificates**. Note the tailnet name (`something.ts.net`).
2. Unraid: install **Compose Manager Plus** from Apps, and turn on SSH in Settings > Management Access.
3. On the Mac, in this folder: `./deploy.sh root@tower.local`
4. On the server: `cd /mnt/user/appdata/health-dashboard && nano .env`, and fill in `DASH_URL` and `ALLOWED_USERS`.
5. `docker compose up -d --build`
6. `docker compose logs tailscale` prints a login link. Open it and approve the device.
7. In the admin console, on the new `health` device, choose **Disable key expiry**.
8. Open `DASH_URL` on a device with Tailscale on.

**Weekly sign-in:** press Sign in to Google, approve, then copy the address of the page that fails to load and paste it back. **Hevy:** use Upload Hevy CSV on the Activity screen.

**Updating:** run `./deploy.sh root@tower` again. It asks for the password once and restarts the dashboard for you. The server's sign-in, data, Hevy files and `.env` are never overwritten.

**Updating by itself:** run `./setup-autoupdate.sh root@tower` once. After that the server checks the `main` branch every 5 minutes and updates itself, so pushing to `main` is all it takes. It tries new code first and keeps the running version if it doesn't load. Changes to `Dockerfile`, `requirements.txt` or `docker-compose.yml` still need `docker compose up -d --build` on the server. See what it's doing with `docker logs health-updater`. With this on, `./deploy.sh` is only for trying something before you push it: the next push replaces it.

Never add a `ports:` section or switch Tailscale to userspace mode: the owner check trusts a header that only `tailscale serve` may set.

## One-time setup

1. In Google Cloud:
   - Make a project and enable the **Google Health API**.
   - Set up the OAuth consent screen as **External**, in Testing mode, and add yourself as a test user.
   - Add these scopes:
     - `googlehealth.sleep.readonly`
     - `googlehealth.health_metrics_and_measurements.readonly`
     - `googlehealth.activity_and_fitness.readonly`
     - `googlehealth.profile.readonly`
2. Create an OAuth client of type **Desktop app**. Download its JSON and save it here as `client_secret.json`.
3. Install the dependencies:
   ```bash
   python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
   ```

## Run it

```bash
python pull.py --debug
```

The first run opens the browser so you can sign in. `--debug` also saves raw API responses to `raw/`, so you can check the field names against what the parser expects. Use `--debug` on the first run and again whenever a number looks off.

After that, run it weekly:

```bash
python pull.py
```

In Testing mode, Google expires the sign-in after 7 days, so expect a browser login about once a week.

## Hevy

Hevy is optional. When you have workouts, export a CSV from the Hevy app and drop it into `hevy/`. The newest CSV is used. Exercises that aren't in `hevy/muscle_map.json` get a guessed muscle group and are listed in the warnings, so add them to the map.

## What the Google Health API actually returns

- **Apple Health data can come through Google Health too.** The pull keeps only the Air's records (`PRIMARY_SOURCE` in `pull.py`). Apple's HRV is SDNN and Fitbit's is RMSSD, so their baselines can't be mixed. Other records are counted in `coverage.txt`.
- **Daily totals (steps, calories, active minutes)** use the `google-wearables` data source family, so iPhone steps aren't added in.
- **Workouts** filter on `exercise.interval.civil_start_time`. `interval.start_time` is rejected.
- **Active minutes** arrive split into light, moderate and vigorous. `active_minutes` is moderate plus vigorous; light is kept separately.
- **Weight** arrives in grams and is converted to kg.
- **There's no readiness score in the API**, so `baselines.recovery_signals` compares HRV and resting HR with your 30-day average and is labelled as derived.

Never commit `client_secret.json`, `token.json`, `.env`, `profile.json`, `data.json`, `raw/`, `build/` or `hevy/*.csv`. `.gitignore` excludes them, and the commit check catches them if they slip through.
