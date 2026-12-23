<p align="center">
  <img src="assets/icon.png" alt="T-Miner logo" width="128">
</p>

<h1 align="center">T-Miner — Twitch Channel Points Miner & Drops Farmer GUI</h1>


<p align="center">
  <strong>Version 1.0</strong> — a multi-account Twitch channel points miner with a modern desktop GUI.
</p>

One Windows executable, dark theme, multiple accounts, unlimited channels, a per-account
proxy, bonus chests, predictions, raids, Twitch Drops and watch simulation. Instead of a
global 10-minute timeout, T-Miner uses per-channel smart retries.

> **Important.** Twitch does not document its internal APIs, and automating watching or
> point collection may violate the Twitch Terms of Service. Use this software at your own
> risk, preferably on an account you can afford to lose. An OAuth token grants full access
> to the account: never share it with third parties.

## Table of contents

- [Screenshots](#screenshots)
- [Features](#features)
- [Quick start from source](#quick-start-from-source)
- [Building a single executable](#building-a-single-executable)
- [First-time setup](#first-time-setup)
- [Proxy](#proxy)
- [Settings](#settings)
- [Actions: channel → account → global](#actions-channel--account--global)
- [Priorities and simultaneous watching](#priorities-and-simultaneous-watching)
- [Mentions, predictions and raids](#mentions-predictions-and-raids)
- [Twitch Drops](#twitch-drops)
- [Channel statistics](#channel-statistics)
- [Checking a bonus right now](#checking-a-bonus-right-now)
- [Why the 10-minute timeout is gone](#why-the-10-minute-timeout-is-gone)
- [Where data is stored](#where-data-is-stored)
- [Logs and diagnostics](#logs-and-diagnostics)
- [Troubleshooting](#troubleshooting)
- [Project structure](#project-structure)
- [Tests](#tests)
- [Limitations](#limitations)
- [License](#license)

## Screenshots


<p align="center">
  <img width="850" alt="T-Miner main window" src="https://github.com/user-attachments/assets/85c9c0a5-09c5-4e3f-b138-ee5a6a947d68" />
</p>

<details>
  <summary><b>Add Account dialog</b></summary>
  <p align="center">
    <img width="500" alt="T-Miner add account dialog" src="https://github.com/user-attachments/assets/2b8a127b-fff9-4aa2-affb-1b3118799dda" />
  </p>
</details>

<details>
  <summary><b>Settings window</b></summary>
  <p align="center">
    <img width="650" alt="T-Miner settings window" src="https://github.com/user-attachments/assets/70f30dfb-9b30-4314-880e-b8bf5dd60d62" />
  </p>
</details>




## Features

- **Modern PySide6 GUI**: dark theme with accents, statistics cards, channel table with
  colored action chips, filterable log panel, system tray and notifications. Each account
  in the sidebar has a status indicator on its avatar (green — running, gray — disabled
  or stopped, orange — error or starting) and shows which channel is being watched
  (for example, `▶ xqc`). The account balance is displayed with a colored points icon,
  and long nicknames are neatly shortened with an ellipsis while remaining fully visible
  in the tooltip.
- **RU / EN interface language**: the UI opens in English by default. The **RU | EN**
  toggle is in the top-left corner of the main window; switching is instant, requires no
  restart and is saved in the settings. The main screen, channel table, log messages and
  tooltips, mentions and all dialogs are translated. Account and channel names, chat
  messages and other user data are never translated.
- **Twitch avatars**: accounts in the sidebar and channels next to their name and login
  show real Twitch profile avatars (loaded from the Twitch CDN and cached in memory; a
  clean initial-letter placeholder is shown while an image is unavailable). Avatars can be
  disabled in **Settings → General → “Show account and channel avatars”** (enabled by
  default). Avatar URLs are saved in the configuration, so they appear immediately on
  the next launch.
- **Multiple accounts**: each account has its own OAuth token, proxy and channel list.
- **Per-account proxy**: HTTP, HTTPS, SOCKS4/SOCKS5 with optional authentication. The
  account proxy is used for all of its channels, PubSub, chat and code sign-in. Channels
  do not have a separate proxy.
- **Bonus chests** are collected automatically from PubSub events and periodic polling.
- **Automatic predictions**: bet channel points using a strategy (follow the majority,
  first/second outcome, highest odds), a share of the balance and a maximum bet.
- **Raids**: T-Miner listens for streamer raids and joins them for points (usually +250
  on the target channel). Duplicate events for the same raid are ignored.
- **Twitch Drops**: T-Miner checks live channels for active campaigns, watches channels
  with available drops, claims rewards from the inventory and from PubSub events
  (`user-drop-events`), and restarts watching after a drop is claimed to start progress
  on the next reward. A channel with available drops shows a small outlined chest icon
  in the lower row next to its login: purple when the action is enabled for the channel,
  dim when disabled.
- **Watch simulation** (`video-play` + `minute-watched`) with optional channel rotation.
- **Three-level action overrides**: bonuses, watching, predictions, raids and drops can
  each be toggled globally, per account and per channel. Resolution order:
  **channel → account → global settings**.
- **Two sign-in methods**: **“Sign in via Twitch (code)”** (TV client token — all actions
  work) or a browser token (balance, channel statuses, watching and passive watch points;
  Twitch rejects bonuses, predictions, raids and drops). See [First-time setup](#first-time-setup).
- **Streamer priorities**: each channel can have priority 0–5. Priority matters when
  there are more live channels than watch slots: higher-priority channels take slots first
  and can replace a lower-priority channel. If there are no more live channels than
  slots, all live channels are watched. Bonuses, predictions and raids work for all
  channels regardless of priority.
- **Up to 4 simultaneous channels per account** (configurable, default 2; 2 is
  recommended because Twitch no longer counts more than two simultaneous watches).
  Priorities decide which channels get the slots when there is competition.
- **Channel status badges**: in fixed slots at the right edge of the **Channel** column,
  small purple outline icons show whether the account follows the channel (heart) and
  whether it is subscribed to it (Sub/Prime, star). The heart and star always occupy
  their own fixed positions, so badges do not shift when nicknames and logins differ in
  length. If both apply, both icons are shown. Statuses are fetched from Twitch and
  refreshed while the miner is running.
- **Channel statistics**: right-click → **“Channel statistics…”** — points for the
  current session, 24 hours, 7 days or 30 days, breakdown by earning reason, collected
  chests, raids, prediction participation, bets and wins/losses. History is stored
  locally and accumulates between runs.
- **Per-account logs** and a separate system log.
- **Chat mentions**: a separate anonymous IRC connection shows who mentioned you, when,
  in which channel and what they wrote, with a tray notification.
- **List sorting**: by status, priority, name, balance or watch time, plus normal column
  header sorting.
- **Smart retries**: an integrity-check failure pauses only the affected channel, with
  exponential backoff (20 → 40 → 80 … up to 180 seconds by default). After several
  consecutive failures (3 by default) a new web session (device ID) is created and
  Client-Version is refreshed. Other channels keep working.
- **Optional bonus notification**: a tray notification when a bonus chest is claimed
  (disabled by default).
- Everything is configured inside the app: poll intervals, rotation, backoff, Client-Id,
  telemetry language, log level and more.
- Tokens are stored locally and encrypted with Windows DPAPI on Windows (bound to the
  current Windows user; on other systems tokens are only base64-encoded).
- Settings and state are saved automatically; a portable mode is available.

## Quick start from source

Requires Python 3.11+.

```powershell
cd T-Miner-GUI
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

Or simply run `run.bat` — it uses `.venv` if it exists.

## Building a single executable

```powershell
cd T-Miner-GUI
.\build.ps1
```

The result is `dist\T-Miner.exe` (a single file, no installer). The script creates
`.venv` if needed, installs dependencies, regenerates the application icons and runs
PyInstaller. The build takes a few minutes; the resulting executable starts slower than
running from source because it unpacks into a temporary folder.

To rebuild without cleaning previous build artifacts:

```powershell
.\build.ps1 -NoClean
```

## First-time setup

1. Click **“Add account”** in the left sidebar.
2. The most reliable option is **“Sign in via Twitch (code)”**:
   - a separate sign-in window opens with a large code (copied to the clipboard
     automatically) and an **“Open twitch.tv/activate”** button;
   - open the link, enter the code and confirm the sign-in;
   - the sign-in window closes automatically, and T-Miner receives a TV-client OAuth
     token, validates it and fills it into the account form.
   Such an account is marked as a TV client: **all actions** work — balance, statuses,
   watching, passive points, bonuses, predictions, raids and drops. Bonus, prediction,
   raid and drop requests first go through the TV client without `Client-Integrity`,
   so Twitch normally does not send an integrity challenge. If it still does, T-Miner
   falls back to the web client (see [Why the 10-minute timeout is gone](#why-the-10-minute-timeout-is-gone)).
3. Alternative — paste a browser token:
   - sign in at `twitch.tv` in your browser;
   - F12 → **Application** (or Storage) → **Cookies** → `https://www.twitch.tv`;
   - copy the value of the **`auth-token`** cookie;
   - paste it into the **“Browser token”** field (the `oauth:` prefix is optional).
   In this mode balance, channel statuses, watching and **passive watch points** work.
   **Bonuses, predictions, raids and drops do not work** — they are active actions and
   Twitch rejects them because of the integrity check. To enable them, click
   **“Sign in via Twitch (code)”** in the account (one sign-in is enough).
4. Optionally specify the account proxy, add channels in bulk and configure the
   **account actions** (they can stay at “Same as global”).
5. Click **“Check token”** — T-Miner shows the login and confirms that the token and
   proxy work.
6. Add channels with **“Channel”** (one by one) or **“Bulk add”**.
7. Click **“Start”**.

Channels can be added as links like `https://www.twitch.tv/example`, logins, or as a
comma/space-separated list. Duplicates are skipped.

## Proxy

The proxy is configured per account only and is used for all of its channels, as well as
for PubSub, chat and code sign-in. Supported formats:

```text
http://host:8080
http://user:password@host:8080
https://user:password@host:8443
socks4://host:1080
socks5://host:1080
socks5://user:password@host:1080
```

An empty field means a direct connection. SOCKS proxies require the `aiohttp-socks`
package (already included in the dependencies). If an older configuration specified a
separate proxy for channels, it is ignored on load: the account proxy is used instead.

## Settings

- **Actions** — global defaults for all accounts and channels: bonuses, watching,
  predictions, raids and drops. Each action can be overridden in an account or channel.
- **General** — simultaneous watches, channel rotation in a slot, minimize to tray,
  start minimized, automatically start the miner when the app launches, show a
  notification when a bonus is claimed (off by default), show account and channel
  avatars, chat mention tracking.
- **Bonuses** — live/offline channel poll intervals and status check interval, first and
  maximum retry delay, automatic device ID rotation threshold and cooldown.
- **Predictions** — strategy, share of the balance and maximum bet. No bet is placed if
  the channel balance is below 10 points. Automatic predictions are enabled on the
  **Actions** tab. Prediction polls do not award points and are not included in
  automatic betting.
- **Network** — Client-Id, Client-Version (usually “auto”), number of PubSub topics per
  connection, telemetry language.
- **Logs** — log level, number of lines kept in the log window and quick access to the
  logs and data folders.
- **About** — application version and disclaimer.

Changes that affect running loops are applied after the miner is restarted — the status
bar reminds you about this. Accounts, channels, actions and proxies cannot be changed
while the miner is running: stop it first. Watch priority can be changed on the fly.

## Actions: channel → account → global

There are five actions: **Bonuses** (chests), **Watching** (watch simulation),
**Predictions** (channel point prediction bets), **Raids** (joining raids) and
**Drops** (Twitch Drops on channels). Each action has three levels:

1. **Global settings** — the **Actions** tab: the default rule for everything.
2. **Account** — the **“Account actions”** section in the account dialog:
   “Same as global”, “Enabled” or “Disabled”.
3. **Channel** — the **“Channel actions”** section in the channel dialog:
   “Same as account”, “Enabled” or “Disabled”.

The effective value is resolved from the most specific level to the most general one:
**channel → account → global settings**. Examples:

- bonuses are enabled globally, the account uses “Same as global”, and the channel is
  set to “Disabled”: chests are not collected on that channel;
- raids are disabled globally and enabled in the account: raids work for all channels of
  that account except channels explicitly set to “Disabled”;
- the channel uses “Same as account” and the account uses “Same as global”: the toggle
  from the **Actions** tab applies.

In the channel table, the **Actions** column shows five colored action chip icons:
a bolt for bonuses, ▶ for watching, a chart for predictions, a flag for raids and a chest
for drops. A colored chip means the action is enabled, a dark chip means it is disabled;
the full list with states is available in the row tooltip. The channel context menu has
**“Channel actions”** to enable/disable an action for all selected channels at once or
reset overrides back to the account settings. The account context menu in the sidebar
has **“Reset account actions”**.

Important: **bonuses, predictions, raids and drops** are active actions. They work only
with a token obtained through **“Sign in via Twitch (code)”**. With a browser token,
**watching and passive watch points** work, while Twitch rejects active actions
(integrity check). Action settings can still be changed freely — the app will explain
the limitation in the log.

## Priorities and simultaneous watching

Twitch counts watches from an account only for a limited number of channels and no longer
counts more than two simultaneous channels. The **“Simultaneous watches”** setting
(1–4, default 2, 2 recommended) controls how many `minute-watched` sessions an account
keeps open.

Each channel can have **priority 0–5**:

- in the channel dialog — the **Priority** field;
- in the table — right-click → **“Watch priority”** (can be applied to several selected
  channels at once), or the **Priority** column with stars.

How it works:

1. Free slots are taken by live channels with the highest priority (for equal priority,
   channels with active drops go first, then channels with fewer total watch minutes).
2. If a high-priority streamer goes live when there are more live channels than slots
   and all slots are busy, it replaces the channel with the lowest priority (for equal
   priority — the channel watched the longest). If there are no more live channels than
   slots, all of them are watched.
3. Priority can be changed on the fly: the miner applies it without a restart.
4. Channels with equal priority get minutes in turn — starting with those that have the
   least total watch time.
5. Bonus chests are collected on **all** enabled channels with the **Bonuses** action
   enabled; priority only affects watch slot allocation.
6. The **Watch** column shows which channels currently occupy slots (`▶ watching`).

When there are more live channels than slots, the rest wait in the queue and get a slot
after another channel rotates or goes offline. Channel rotation is configured in minutes;
`0` (the default) keeps a channel until the stream ends.

## Mentions, predictions and raids

**Mentions.** When the miner starts, it opens a separate anonymous IRC connection to
Twitch chat for each account. When a message contains `@your_login` or someone replies to
you, a notification appears in the app and an entry is added to the **Mentions** window:
time, account, channel, author and message text. Double-clicking an entry opens the
channel on Twitch. No OAuth token is used for chat.

**Predictions.** Enable the **Predictions** action on the **Actions** tab (or override
it per account/channel) and choose a strategy. T-Miner subscribes to channel prediction
events (`predictions-channel-v1`) and places a bet in the final seconds before the
prediction window closes, once the odds have formed. The bet is limited by the share of
the balance and the maximum bet; if the balance is below 10 points, the bet is skipped.
Results (win/loss and points) are written to the log with the `[PREDICT]` tag.
Predictions are an active action and require code sign-in.

**Raids.** When a streamer starts a raid, a `raid_update_v2` event arrives via PubSub on
the `raid.<channel id>` topic. T-Miner sends the `JoinRaid` mutation with `raidID`
through the TV client (persisted query) and writes
`[RAID] ... joining raid on <channel>` to the log. For joining a raid Twitch usually
awards **+250 points** on the target channel — the award arrives as a separate
`points-earned` event with reason `RAID` and is also logged:
`[RAID] +250 points ... for joining a raid`. Duplicate events for the same raid are
ignored. Raids are an active action: they work with a TV token (code sign-in); with a
browser token Twitch rejects `JoinRaid`, and the app logs a one-time warning. Raids can
be enabled or disabled for the whole account and for individual channels.

## Twitch Drops

The **Drops** action is enabled by default and is configurable on all three levels
(global settings → account → channel). Every few minutes (1–5 minutes depending on the
status poll interval) T-Miner checks live channels for active campaigns using
`DropChannelCampaignsProgress` (the campaign must be running now and the reward group of
type `WATCH` must be `IN_PROGRESS`); if that query is unavailable, it falls back to
`DropsHighlightService_AvailableDrops`. A channel with available drops shows a small
outlined chest icon in the lower row right next to the login: purple when drops are
being collected for the channel, dim when the action is disabled for it.

At equal priority, channels with active drops get preference when allocating watch slots
(even if the **Watching** action is disabled — a session is needed to make campaign
progress). While a slot is occupied by a drops channel, rotation does not replace it
with a regular channel. Reward inventory is polled once a minute, and `drop-progress`
and `drop-claim` events arrive from the PubSub topic
`user-drop-events.<account id>`. Ready rewards are claimed with the
`DropsPage_ClaimDropRewards` mutation; after a successful claim the watch session is
restarted (`video-play`) so Twitch starts progress on the next reward. All related log
lines are tagged `[DROPS]`. Collecting drops and claiming rewards require
**“Sign in via Twitch (code)”**.

## Channel statistics

Right-click a streamer → **“Channel statistics…”**. The window shows:

- **points earned** for the selected period and the number of point events;
- **breakdown by reason**: watching, bonus chests, raids, predictions, watch streaks,
  bounties, etc., with shares;
- **bonuses** — how many chests were collected and how many points they gave;
- **raids** — how many raid joins were successful;
- **predictions** — how many channel predictions had a bet;
- **bets** — how many bets were placed, won and lost.

Periods: **current session**, **24 hours**, **7 days**, **30 days**. The window refreshes
every 5 seconds while open.

Twitch **does not provide an API for channel points earning history**: only the current
balance and available chests are exposed. T-Miner therefore builds statistics locally
from events seen while the miner is running (PubSub `points-earned`, collected chests,
raids, bets and prediction results) and stores them in
`%APPDATA%\TMiner\history\<account id>.jsonl` for 45 days (`data\history\<account id>.jsonl`
in portable mode). Events are not recorded while the app is closed, but 24 h / 7 d / 30 d
stats accumulate between runs. Prediction polls are not counted in statistics — the miner
does not participate in them and Twitch does not award points for them.

## Checking a bonus right now

Bonus chests are collected automatically: T-Miner listens for the `claim-available` event
and also polls channels periodically. To check a channel immediately (right after
startup or after an error), right-click the streamer → **“Check bonus now”**. The command
works when the **Bonuses** action is enabled for the channel. If there is no chest, the
log shows “no bonus chests available right now”.

## Why the 10-minute timeout is gone

Old behavior: any integrity-check error stopped bonus collection on all channels for
10 minutes. New behavior:

1. An error is handled **for one channel only**.
2. The delay grows exponentially: 20, 40, 80, 160, 180 seconds (configurable first and
   maximum delay).
3. Other channels continue collecting bonuses and points.
4. After 3 consecutive failures (configurable, with a 30-minute cooldown by default),
   the app creates a new web session (device ID), resets the integrity token and forces a
   Client-Version refresh.
5. As soon as a new bonus appears, the channel tries to claim it again.

To collect bonuses, predictions, raids and drops without an integrity check, use an
account added through **“Sign in via Twitch (code)”** — this is the device-code flow used
by the reference miner by rdavydov. Twitch issues a TV-client token, and bonus,
prediction-bet, raid and drop requests rely on persisted queries with the TV `Client-Id`
(`ue6666qo983tsx6so1t0vnawi233wa`) and no `Client-Integrity` header. This TV token +
TV Client-Id pair normally does not trigger an integrity challenge; a browser cookie
token with the TV Client-Id is not accepted by Twitch. If the TV client still requests
integrity, the app falls back to the web client (first without a header, then with
`Client-Integrity`). The full error reason is logged only on the first failure; after
that, only a short DEBUG line is written to keep the log clean. If a token is rejected,
the interface marks the account in red and suggests updating it.

With a **browser token**, balance, channel statuses, watching and **passive watch
points** work. Twitch rejects bonuses, predictions, raids and drops — use **“Sign in via
Twitch (code)”** for them. These limitations are shown explicitly in the account dialog,
during token validation, in the sign-in help and in the log when the miner starts.

## Where data is stored

By default, T-Miner stores its data in:

```text
%APPDATA%\TMiner\
  config.json                 # accounts, channels, settings (tokens encrypted with DPAPI)
  state\<id>\state.json       # device_id, sessions, Client-Version cache
  history\<id>.jsonl          # local channel statistics (45 days)
  logs\miner.log              # rotating log file
```

On non-Windows systems the base directory is `~/.config/TMiner/`.

To make a build portable, create a file named `portable.flag` next to the executable (or
in the project root when running from source) — data will be stored in a `data` folder
next to the executable.

The configuration file does not contain tokens in plain text on Windows (DPAPI). On other
systems tokens are only base64-encoded. Either way, never share your settings folder with
third parties.

## Logs and diagnostics

- `[BONUS]` — chests and claim errors;
- `[POINTS]` — point awards and balance changes;
- `[WATCH]` — watch sessions and rotation;
- `[RAID]` — joining raids and raid point awards;
- `[PREDICT]` — prediction bets and results;
- `[DROPS]` — available Twitch Drops, progress and reward claims;
- `[CHAT]` — chat mentions;
- `[LIVE]` / `[OFFLINE]` — channel status transitions.

Enable the `DEBUG` level in settings for detailed diagnostics. The log file is at
`%APPDATA%\TMiner\logs\miner.log`.

On a connection failure (`[WinError 10054]`, timeout, unavailable proxy), the UI log at
`INFO` level and above shows one clear line, for example:
`[ERROR] Connection to Twitch lost (connection reset). Reconnecting in 5 s…`
When an account starts, the app retries the connection itself with a 5 → 10 → 20 → 30 s
delay. Full stack traces (`Traceback`) are always saved to `miner.log`, and appear in the
UI log only when the `DEBUG` level is selected.

## Troubleshooting

- **Token rejected** — copy a fresh `auth-token`; check that you did not change your
  password or sign out of the session.
- **TLS certificate error (`unable to get local issuer certificate`)** — update to the
  latest build: it bundles its own CA bundle (certifi) and also loads Windows
  certificates, so it works in a clean Windows Sandbox. Behind a corporate proxy,
  install the proxy's root certificate into Windows.
- **HTTP 429** — increase poll intervals and the channel status check interval.
- **Integrity check fails** — try another account proxy or another account, check the
  system clock; the app already refreshes the token, Client-Version and device ID.
- **SOCKS proxy does not work** — check that `aiohttp-socks` is installed and verify the
  URI format.
- **Channel “not found”** — check the login; closed or deleted channels are unavailable.

## Project structure

```text
miner/
  constants.py      public Twitch endpoints and defaults
  models.py         configuration, login/token/proxy validation
  config_store.py   atomic JSON storage and configuration migrations
  paths.py          application data paths
  security.py       DPAPI token encryption on Windows
  tv_auth.py        device-code sign-in flow
  state.py          device_id and web sessions
  history.py        local channel statistics (JSONL, 45 days)
  net.py            HTTP sessions and proxies (HTTP/SOCKS)
  gql.py            GraphQL, integrity, bonuses, predictions, raids, drops
  spade.py          watch telemetry
  pubsub.py         WebSocket PubSub with sharding
  chat.py           anonymous IRC chat and mentions
  engine.py         accounts, channels, actions, backoff, watching, predictions, raids, drops
  logging_setup.py  file and UI logging
gui/
  app.py            QApplication, palette, styles
  main_window.py    main window and engine events
  table_view.py     channel table
  sidebar.py        account list
  log_panel.py      per-account log panel
  mentions.py       mentions window
  dialogs.py        account/channel/settings and statistics dialogs
  widgets.py        cards, table model, log view
  avatars.py        asynchronous loading, cache and rendering of Twitch avatars
  i18n.py           Russian/English interface and log translations
  theme.py          QSS theme
  icons.py          vector icons and application logo
tests/              offline test suite
tools/make_icon.py  generates icon.ico and icon.png
```

## Tests

```powershell
.venv\Scripts\python.exe -m pytest -q
```

Covered: configuration validation and migrations, backoff, GraphQL integrity retries,
prediction bets, raids (`JoinRaid`), Twitch Drops (campaigns, reward inventory,
`DropsPage_ClaimDropRewards`, PubSub events), three-level actions (channel → account →
global settings), local history and statistics aggregation for session/24 h/7 d/30 d,
IRC mention parsing, Spade event encoding, watch priorities/slots, application data
paths, avatar loading/rendering (including the visibility toggle), and GUI smoke tests
(offscreen). No network requests are made in the tests.

## Limitations

- Watch points, bonuses, predictions, raids and Twitch Drops progress depend on Twitch
  server-side checks that can change at any time.
- **Points history** is available only as local statistics: Twitch does not expose earning
  history through its API, so only events seen by the running miner are recorded (kept
  for 45 days).
- **Bonuses, predictions, raids and drops** work only with a token obtained through
  **“Sign in via Twitch (code)”** (TV client). A browser token is suitable for balance,
  statuses, watching and passive watch points.
- PubSub `claim-available` may be unavailable if there is a token problem — bonuses are
  still found by periodic polling.
- Twitch internal APIs may change at any time.
- This project is not affiliated with or endorsed by Twitch.

## License

Released under the [MIT License](LICENSE).

Copyright (c) 2026 aetherial999.
