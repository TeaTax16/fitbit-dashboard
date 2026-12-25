# iPhone widgets

Widgets for the home screen and lock screen, drawn by [Scriptable](https://apps.apple.com/app/scriptable/id1405459188), a free app (iOS 17 or newer). HealthGrid needs to be on a server your iPhone can reach, as in [server.md](server.md), and Tailscale has to be on.

<img src="widgets.png" width="720" alt="Four widgets filled with made-up numbers">

## Add them

On your iPhone:

1. Open HealthGrid, go to **Settings** and press **Copy widget script**. Your address is already filled in.
2. In Scriptable, press **+**, paste, name it `HealthGrid` and press **Done**. Press it once to see a preview and check it can connect.
3. Hold your home screen, press **Edit > Add Widget**, choose **Scriptable** and a size.
4. Hold the new widget, press **Edit Widget** and pick `HealthGrid` under **Script**.

| Size | Shows | Parameter |
|---|---|---|
| Small | Last night and the week, naps included | `sleep`, or empty |
| Small | HRV against your 30-day average, resting heart rate | `recovery` |
| Small | Steps today and the week | `steps` |
| Medium, large | Your grid, last 14 days | |
| Lock screen, round | One number | `sleep`, `recovery` or `steps` |
| Lock screen, wide or above the clock | Sleep, HRV and steps | |

Pressing a widget opens the matching screen.

## Good to know

- iOS decides when widgets update, often every 15 minutes or longer. They show what your server last synced and don't start a sync themselves.
- If your server can't be reached, the last numbers stay, with the time they're from once they're an hour old. A copy is kept on your iPhone for this.
- **Sign in** in red means Google's weekly sign-in has run out. Press the widget to open HealthGrid and sign in.
- After an update that changes the widgets, copy the script again.
