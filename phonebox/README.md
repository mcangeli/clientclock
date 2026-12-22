# ClientClock on PhoneBox

Client buttons, start/stop, switching clients, and a live timer. ClientClock and PhoneBox's desktop agent run on the same Windows PC. Changes sync with the PC app and Stream Deck.

## Quick setup (ClientClock 1.5.1 or later)

1. Open PhoneBox's desktop agent and connect your phone. Confirm a normal PhoneBox widget works.
2. **Save any changes in PhoneBox's settings page first.**
3. In **ClientClock**, open **File → PhoneBox setup**. Leave the desktop port at **8765** unless you changed PhoneBox's local port.
4. Click **Add ClientClock to PhoneBox**. ClientClock adds its page and three shortcuts, and turns on its timer updates. A backup of the previous PhoneBox settings stays in ClientClock's local `data/backups/` folder.
5. Reload PhoneBox's desktop settings. Open the new **ClientClock** page. If the phone has a selected list of pages, select ClientClock under **PhoneBox → Phones** too.

There is no code to copy or paste, and nothing to upload in **Plugins**. Existing pages, shortcuts, phone selections, connection settings, and plugin approvals are kept. Repeating setup does not add duplicate controls. If the same ClientClock IDs already have different settings, setup stops and explains the conflict instead of overwriting them.

Tap a client to start, tap it again to stop, or tap another client to switch. **Stop timer** stops the current activity; **Open app** opens ClientClock on the PC. Client buttons refresh automatically when clients are added or archived.

Keep ClientClock running, minimized if you prefer. **File → Start with Windows** also starts its enabled PhoneBox bridge when you sign in. Timer tracking does not require internet access.

## Why the plugin ZIP uploader is different

PhoneBox's current native plugin format uses a ZIP with `plugin.json`, but native plugins do **not** have `phonebox.run()` or shortcut access. They can display a timer but cannot provide our start/stop controls. The ClientClock control panel therefore uses PhoneBox's separate **Custom HTML** widget. Automatic setup above adds it as a page; no plugin ZIP is needed.

The earlier **Copy shortcut settings** button was in ClientClock, not PhoneBox. There is no matching paste/import button for that array in PhoneBox. Version 1.5.1 replaces that confusing flow with automatic setup.

## Optional: import just the page

For an existing setup whose three ClientClock shortcuts already work, open **PhoneBox → Pages → Import** and choose **ClientClock-page.json** from this folder. This is a **page JSON**, not a plugin ZIP.

PhoneBox asks whether to keep the Custom HTML: approve it to keep the controls. It may then ask whether to replace existing pages: choose **Cancel / add after existing pages** to keep your current pages. Finish with **Save**. A page import brings in the panel only; use automatic setup for the three shortcuts.

The editable panel is `ClientClock.html`. To show only certain clients, change `const CLIENT_IDS = [];` to their IDs in the desired order, such as `[2, 5, 1]`. The empty list shows all clients. Import your edited HTML as a Custom HTML widget rather than a native plugin.

## Troubleshooting

- **No Add ClientClock button:** update ClientClock to 1.5.1. Back up and exit the old app, replace its EXE and `phonebox/` folder, keep its `data/` folder, then reopen it.
- **Cannot connect:** keep PhoneBox's desktop agent open and check its local port. Setup requires a PhoneBox version that supplies the `X-Config-Version` settings header; update PhoneBox if asked.
- **Settings changed during setup:** save or reload PhoneBox settings, then try again. Setup refuses a stale save to protect other edits.
- **Different settings already exist:** a page or shortcut with a ClientClock ID was found but does not match this installation. Review it in PhoneBox before renaming or removing it. Setup does not overwrite it.
- **Disconnected panel:** keep both desktop apps running; enable PhoneBox in ClientClock. Timer buttons disable when updates stop.
- **No timer change confirmed:** inspect the PC app and shortcuts before trying again. A press is not assumed to have succeeded.
- **Moved ClientClock:** update the three shortcut program paths in PhoneBox. If using Windows startup, re-enable it from the new app location too.

Connection codes and activity notes stay on the PC. The bridge sends client names/IDs and the running timer to the PhoneBox desktop agent and paired panel. Disable the bridge checkbox to stop updates; the last pushed value expires within ten seconds. PhoneBox settings backups can contain private settings: do not share your local `data/` folder.

Automated tests cover merging settings without replacing other pages, repeat setup, conflicts, backups, version checks, uncertain saves, timer API calls, and panel buttons. Testing with a physical PhoneBox device is still pending.

References: [PhoneBox's native plugin limits](https://github.com/ersinkoc/phonebox/blob/main/docs/PLUGINS-DESIGN.md), [Custom HTML and numeric shortcuts](https://github.com/ersinkoc/phonebox/blob/main/docs/GUIDE.md#numbers-for-a-shortcut).
