# ClientClock

Local Windows time tracking with client buttons, Stream Deck controls, an optional PhoneBox panel, and monthly timesheet exports. No account or cloud service is required to track time.

![ClientClock with example clients](docs/ClientClock%20screenshot.png)

## What it does

- Start, stop, or switch clients with one press. Only one activity runs at a time.
- Edit notes and billable status while a timer is running.
- Set a default billable status for each client; override individual entries.
- Show today's actual time, billable hours, and non-billable time.
- Round each billable entry **up to a quarter hour** in decimal hours: 40 minutes → 0.75.
- Export a month's detailed entries, client totals, and daily totals as CSV.
- Add missed time, edit completed entries, archive clients, and back up your data.
- Choose light, dark, or Windows appearance; optionally start minimized with Windows.

## Stream Deck

The included plugin has **Client timer** and **Stop / current timer** actions. Enter the connection code once in a button's Connection settings. All keys share it; additional keys only need their client selected. Starting time in the app updates the keys too.

See [the Windows guide](docs/Windows%20guide.txt) and [quick-start PDF](docs/START%20HERE.pdf).

## PhoneBox (new in 1.5; hardware testing pending)

The optional [PhoneBox](https://github.com/ersinkoc/phonebox) integration provides client buttons, toggle/start/stop, switching, a live current timer, and an Open app button. It uses the same local API and ledger as Stream Deck. There is no connection code to re-enter: shortcuts run ClientClock from its existing folder on the PC.

In ClientClock 1.5.1, open **File → PhoneBox setup → Add ClientClock to PhoneBox**. It adds the page and three shortcuts together, with a local backup and checks against conflicting edits. No settings need copying. See [PhoneBox setup](phonebox/README.md).

This uses a Custom HTML page. PhoneBox's native plugin ZIPs cannot run shortcuts, so their uploader cannot install the timer controls. An optional `ClientClock-page.json` is provided for **Pages → Import**. Automated tests cover setup, the bridge, and widget; a physical phone/agent test is still needed.

## Run from source

Requires Windows and Python 3.13 with Tkinter. Runtime uses only Python's standard library.

```powershell
python source/app.py
```

The app creates `data/` beside `source/`. Do not commit or share that folder. Packaged copies keep data beside `ClientClock.exe`.

## Test

With Python 3.13 and Node.js 22 installed:

```powershell
python -m unittest discover -s source -v
npm ci --prefix streamdeck/com.local.clientclock.sdPlugin
npm test
```

Tests use temporary ledgers, example clients, and local fake Stream Deck/PhoneBox servers. They do not open your working database.

## Build the Windows ZIP

```powershell
python -m pip install -r requirements-build.txt
npm ci
npm ci --prefix streamdeck/com.local.clientclock.sdPlugin
python scripts/build_windows.py
```

Builds `dist/ClientClock-Windows.zip`, containing the app, Stream Deck installer, PhoneBox widget, and guides. Source is included. The build copies an explicit set of files and excludes personal data, backups, and connection settings.

## Updating

Back up your data in **File → Back up data**, then exit the app during a break. Copy the new EXE and `phonebox/` folder into the existing app folder. Keep your existing `data/` folder. Reopen ClientClock from that folder. Existing client defaults, notes, running-history, pairing, and appearance remain in your local data.

The Stream Deck plugin does not need reinstalling for the 1.5 PhoneBox addition. Each coworker keeps their own data; there is no team sync or automatic app updater.

## Local connections and privacy

ClientClock listens only on `127.0.0.1:47831`. Requests require the local connection code, and browser-origin requests are rejected. Optional PhoneBox updates go only to its desktop agent on `127.0.0.1:8765` (configurable). They include client names/IDs and the running timer, which PhoneBox displays on paired panels; notes and connection codes are omitted. Timer updates expire after ten seconds if the bridge stops.

For isolated development, `CLIENTCLOCK_DATA` selects a separate data folder and `CLIENTCLOCK_PORT` selects a local port. Do not point a development copy at your working data.

ClientClock is licensed under [GPL-3.0](LICENSE), as selected for this repository. This is unsigned Windows software. Third-party distribution notices are in [licenses/](licenses/); `ws` also supplies its license when installed.
