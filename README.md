<div align="center">
<img src="icon.svg" width="88" alt="">

# HealthGrid

**Your Fitbit and gym data on one private page, drawn as a grid.**

[![Checks](https://github.com/TeaTax16/healthgrid/actions/workflows/checks.yml/badge.svg)](https://github.com/TeaTax16/healthgrid/actions/workflows/checks.yml)

</div>

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/today-light.png">
  <img src="docs/today-dark.png" alt="The Today screen: a grid with a row each for sleep, HRV, resting heart rate, steps, active minutes and gym, and a column per day">
</picture>

HealthGrid reads your sleep, heart, activity and weight from the Google Health API, adds your workouts from [Hevy](https://www.hevyapp.com), and turns them into a dashboard you host yourself. Brighter cells are better days *for you*: each row is shaded against your own last 90 days, not someone else's average.

**Try it now:** download [`index.html`](index.html) and open it. It's the whole app, filled with made-up numbers, and needs no setup.

## What it shows

| Screen | |
|---|---|
| **Today** | The grid, last night's sleep, HRV and resting heart rate against your baseline, steps, weight, latest workout |
| **Sleep** | Hours per night, naps, stages, efficiency, bedtime and wake time |
| **Heart** | Resting heart rate and HRV trends, blood oxygen, breathing rate, skin temperature |
| **Activity** | A year of gym sessions with streaks, steps, activities, walks, lifting volume and personal records |
| **Body** | Weight and calories burned |

It works on phones, follows your light or dark setting, and can be added to your home screen. On an iPhone there are [widgets](docs/widgets.md) too.

<img src="docs/widgets.png" width="720" alt="iPhone widgets for sleep, heart rate variability and steps, and the grid, filled with made-up numbers">

<details>
<summary><b>More screenshots</b></summary>
<br>

| Sleep | Activity | Phone |
|---|---|---|
| <img src="docs/sleep.png" alt="Sleep screen"> | <img src="docs/activity.png" alt="Activity screen"> | <img src="docs/phone.png" width="300" alt="Today screen on a phone"> |

</details>

## Get started

You need Python 3.11 or newer, a Google account with Fitbit data, and about 15 minutes for Google's side of the setup. It was built with a Fitbit Air; other Fitbit devices that sync to Google Health may work but haven't been tried.

```bash
git clone https://github.com/TeaTax16/healthgrid.git
cd healthgrid
git config core.hooksPath .githooks
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python serve.py
```

Your dashboard opens at http://127.0.0.1:8765. Go to **Settings** (the cog) to add your Google key and sign in; **[docs/setup.md](docs/setup.md)** walks you through getting one. After that it syncs each time you load it.

To reach it from your phone, **[docs/server.md](docs/server.md)** covers running it on a home server behind Tailscale, including automatic updates from GitHub.

## How it works

```
Fitbit ──> Google Health API ──┐
                               ├──> pull.py ──> data.json ──> render.py ──> build/index.html
Hevy ────> CSV export ─────────┘
```

| File | Does |
|---|---|
| `pull.py` | Fetches the last 90 days, merges Hevy workouts with heart rate, works out baselines |
| `render.py` | Puts your data into the design and saves your page |
| `serve.py` | Serves the page and syncs when you open it |
| `settings_store.py` | Checks and stores what you add in Settings |
| `widget.js`, `widgets.py` | The iPhone widgets, and the few numbers they show |
| `index.html` | The design: one file, no build step, no framework |
| `demo.py` | Fills `index.html` with made-up numbers |
| `update.py` | Keeps a server on the latest `main` |

## Your data stays yours

- It goes from Google to your machine and nowhere else. There's no HealthGrid server, account or tracking. The page loads its fonts from Google Fonts.
- Access to Google Health is read-only.
- Keys you add in Settings are stored on your machine, readable only by you, and never sent back to the browser.
- Your keys, data and finished page are ignored by Git. A commit check, which also runs on every push here, looks for keys and real health data in case something slips through.

## Good to know

- Google signs you out every 7 days while your Google project is in Testing mode, so expect one quick sign-in a week.
- Hevy is optional. Its CSV export is free; its API isn't supported yet.
- The "Recovery" headline compares your HRV with your own 30-day average. It isn't Fitbit's readiness score, and none of this is medical advice.

## Credits

Icons from [Tabler](https://tabler.io/icons) (MIT), type in [IBM Plex](https://www.ibm.com/plex/). [OpenFit](https://github.com/FlavioAdamo/openfit) was a helpful reference for the Google Health API, and the idea of keeping all the data in one swappable object came from an [Athlete AI Community](https://www.skool.com/athlete-ai-community) lesson.

## Licence

[MIT](LICENSE): use it, change it and share it, as long as you keep the copyright notice.

HealthGrid is a personal project and isn't affiliated with Google, Fitbit, Hevy or Tailscale.
