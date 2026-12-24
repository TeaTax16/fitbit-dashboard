# Setup

Start with the commands under **Get started** in the [README](../README.md). Then start HealthGrid and open **Settings** (the cog):

```bash
.venv/bin/python serve.py
```

Everything below happens there or in your browser; there are no files to edit.

## 1. Connect Google Health

In the [Google Cloud console](https://console.cloud.google.com), signed in to the account your Fitbit uses:

1. Create a project and enable the **Google Health API**.
2. Set up the OAuth consent screen: choose **External**, leave it in **Testing**, and add yourself as a test user.
3. Under **Data access**, add these scopes, each starting with `https://www.googleapis.com/auth/`:
   - `googlehealth.sleep.readonly`
   - `googlehealth.health_metrics_and_measurements.readonly`
   - `googlehealth.activity_and_fitness.readonly`
   - `googlehealth.profile.readonly`
4. Create an OAuth client of type **Desktop app** and download its JSON.

In HealthGrid's **Settings**, choose **Upload Google's file**, or type in the client ID and secret. The key is checked with Google before it's saved, and it's never shown again.

## 2. Sign in

Click **Sign in to Google** and tick all four permissions. Google warns that the app isn't verified; that's expected, because the app is yours.

Each time you load the page it shows the last data straight away, syncs in the background, and reloads if anything changed. It syncs at most once a minute. The data is only as fresh as your band's last sync to the Fitbit app.

## 3. Add Hevy (optional)

No key needed. Export your workouts as a CSV from the Hevy app, then use **Upload Hevy CSV** in Settings or on the Activity screen. The newest file is used.

Exercises that aren't in `hevy/muscle_map.json` get a guessed muscle group. After a sync, `coverage.txt` lists them so you can add them to the map.

## 4. Make it yours (optional)

Copy `profile.example.json` to `profile.json` to add a daily checklist to the Today screen:

```json
"checklist": [
  {"label": "8,000 steps", "auto": "steps", "target": 8000},
  {"label": "In bed by 11", "auto": "bedtime", "target": "23:00"},
  {"label": "Stretch"}
]
```

`auto` items tick themselves from your data: `steps`, `active`, `workout`, `activity`, `walk`, `sleep`, `bedtime` or `weigh_in`. Leave `auto` out for a box you tick by hand.

## Commands

| | |
|---|---|
| `python serve.py` | Open the dashboard and keep it in sync |
| `python pull.py` | Sync once, without the server |
| `python pull.py --debug` | Also save Google's raw replies to `raw/`, for when a number looks wrong |
| `python pull.py --no-browser` | Stop with a message instead of opening a sign-in window |
| `python demo.py` | New made-up numbers for `index.html` |

To change the design, edit `index.html`. Your own page, `build/index.html`, is rebuilt from it on every sync.

## Notes on the Google Health API

Things that took some finding out:

- Apple Health records can arrive through Google Health too. Only Fitbit records are used (`PRIMARY_SOURCE` in `pull.py`), because Apple measures HRV as SDNN and Fitbit as RMSSD, so they can't share a baseline. The others are counted in `coverage.txt`.
- Daily totals use the `google-wearables` source family, so phone steps aren't added on top.
- Exercise has to be filtered on `exercise.interval.civil_start_time`; `interval.start_time` is rejected.
- Active minutes arrive split into light, moderate and vigorous. "Active" here means moderate plus vigorous.
- Weight arrives in grams.
- No readiness score turned up in the API.
