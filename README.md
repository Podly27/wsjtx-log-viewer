# WSJT-X Log Viewer

English desktop viewer for Windows, Linux and macOS. Reads your **live `wsjtx_log.adi` directly**, checks changes every second, and reloads complete QSOs automatically. The log is read directly without a separate import database. Viewing never changes your source log. QSO edits are stored in a separate temporary file and highlighted pale yellow. The original is overwritten only after confirmation with WSJT-X closed; a backup is created.

## Screenshots

### Light

![WSJT-X Log Viewer in light mode](docs/images/screenshot-light.png)

### Dark

![WSJT-X Log Viewer in dark mode](docs/images/screenshot-dark.png)

## Features

- Light / Dark / System appearance selector, remembered across launches; System follows live OS appearance changes.
- Sortable QSO table with callsign, UTC date/time, band, frequency, mode, reports and grid.
- Today / Last 7 days / Last month / Last year / All and a band selector.
- Remembers date range, band, callsign search, map zoom and position, map source and grid visibility after restart.
- Resizable window with a bottom-right resize grip and compact controls.
- Remembers window size, position and the table/map divider, including when the map is hidden.
- An optional Maidenhead grid overlay reveals labelled four-character squares when zoomed in (up to 64×). Station markers remain uncluttered; hover for callsign and locator.
- Detailed OpenStreetMap tiles with local HTTP cache, zoom to street level, and an Offline Natural Earth fallback. Online tiles require internet.
- Proportional world map with mouse-wheel zoom, +/− buttons, drag-to-pan and Reset, plus an on/off switch and callsign tooltips. Positions use Maidenhead grid centres; QSOs without valid grids remain in the table.
- Live WSJT-X UDP decodes on the currently tuned band, with small antenna markers and a five-minute last-heard lifetime.
- Band-coloured map markers with a legend; overlapping bands share a segmented marker.
- Case-insensitive partial callsign search, combined with date and band filters for the table, map and filtered ADI export.
- Right-click QSO editing with temporary corrections, pale yellow cells and confirmation before overwriting the original log.
- QRZ.com XML lookups for cached station names, 6/8-character locators and profile coordinates, configured from **QRZ.com…**, with optional secure XML login storage and automatic restoration after restart.
- Manual or opt-in automatic QRZ Logbook uploads, with persistent per-QSO upload status in the **QRZ** column.
- Export the current filtered/sorted snapshot as ADI, preserving original fields and type indicators, including unknown application fields; fills missing names/locators from QRZ when enabled and exports locators at 4 characters.
- Remembers the log path and map preference. Detects appends, truncations and file replacements. If the file temporarily disappears or cannot be read, keeps the last successful snapshot and retries.

## Run

Python 3.9+ (macOS 13+ for the pinned Qt build):

```sh
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Choose **Open log…** once and select the active WSJT-X log. Common default paths are checked automatically:

- Windows: `%LOCALAPPDATA%\WSJT-X\wsjtx_log.adi`
- Linux: `~/.local/share/WSJT-X/wsjtx_log.adi`
- macOS: `~/Library/Application Support/WSJT-X/wsjtx_log.adi`

WSJT-X instances/custom configurations can use other directories; select the actual file. A partial trailing QSO is withheld until `<EOR>` is written. Filters remain selected on reload.

Dates are UTC. Last 7 days includes today and six preceding dates. Last month/year are rolling calendar windows including both endpoints (month-end clamped). All includes undated records; date filters exclude them and future dates. Bands come from the log's BAND field.

## Editing QSOs

1. Right-click a QSO and choose **Edit QSO…**.
2. Edit the callsign, UTC date/time, band, frequency, mode, reports, locator or name.
3. Click **Save temporary changes**. The original log remains unchanged; corrected cells turn pale yellow.

Filters, the map and **Export ADI…** use the corrected data immediately. Temporary edits survive restarts and new QSOs arriving from WSJT-X.

When WSJT-X closes, the viewer asks whether to save the corrections and overwrite the original log. **Yes** creates a timestamped backup beside the log before saving. **No** keeps the temporary edits for later and for export. Use **Edits → Save to original…** to retry, or **Edits → Discard edits…** to remove the pending corrections. Saving to the original requires WSJT-X to be closed.

If an edited source QSO changes or disappears, the viewer retains the temporary correction and reports a conflict. Export and overwrite are paused until the conflict is resolved or the temporary edits are discarded.

## Compact controls

The first row contains **Open log…**, **Export ADI…**, the **QRZ.com** menu and appearance. **Edits** appears only while temporary corrections exist. The second row contains the date-range dropdown, band, callsign search, map and live switches, and **UDP…**. Controls wrap in narrow windows. Hover **Open log…** for the monitored path; hover a status for its full text.

The selected date range, band and callsign search are remembered after restart. A saved band remains selected even while the log is unavailable or currently contains no QSOs on that band. The map restores its zoom, geographic centre, map source and grid-square visibility, including when the window size changes. **Reset** replaces the remembered view with the world view. Existing map/live switches and UDP settings continue to be remembered.

Window size, position and the table/map divider are also restored after restart. Hiding the map retains the last visible divider setting. Saved window geometry is adjusted to available screens when a monitor is disconnected.

## QRZ.com names and locations

1. Open **QRZ.com → QRZ.com…** and enter your QRZ username and password.
2. Click **Test login**. Full coordinates require appropriate QRZ XML subscription access.
3. Choose **Filtered stations** or **Selected stations**. For the latter, select the QSO rows in the table first.
4. Click **Download station details** to fetch names, locators and coordinates. Duplicate callsigns are queried once; downloaded profiles are skipped unless **Refresh station details already downloaded** is checked. Older coordinate-only caches are refreshed automatically on the next download.

Use **Stop** to cancel a download while keeping the details already received. **Use QRZ names and locators in the viewer** controls the QRZ enrichment in the table, map and filtered ADI export. With **Save XML login securely in the system credential store** enabled, the XML username and password are restored after restart. Session keys remain memory-only.

Downloaded names, locators and coordinates are cached locally. Existing QSO names take priority; missing names use the QRZ profile name. The table and map use a 6- or 8-character locator when available. An 8-character cell can be calculated from user-supplied QRZ coordinates; a locator-only response retains its supplied precision. Postal-code, state and country-centre locations are excluded. A valid QSO locator takes priority if QRZ points to a different cell; compatible finer QRZ details refine it. QSOs without a locator can use the QRZ profile location. Hover a station to see its name, location source and download date.

**ADI export always uses 4-character GRIDSQUARE values**, including when the QSO or QRZ has a longer locator. Missing names and locators are filled from cached QRZ details when enabled. Other fields and type indicators are retained. The watched WSJT-X log, temporary corrections and QRZ upload receipts are unchanged by profile downloads. [QRZ XML API documentation](https://docs.qrz.com/development/xml-spec/).

### Secure XML login storage

In **QRZ.com…**, enter the XML username and password and leave **Save XML login securely in the system credential store** enabled. Click **Test login** to verify XML access, then **Close**. Close also saves the entered login if no lookup is requested. Cancel discards unsaved changes to the login fields.

The XML login and Logbook API key share one protected item in macOS Keychain, Windows Credential Manager or Linux Secret Service, with independent storage preferences. The item is read once per app process. Both are restored when the viewer starts, so automatic name/locator lookups and pending refreshes resume. The old username preference is removed after secure storage succeeds. Session keys are never persisted.

Uncheck the storage option to remove the saved XML login. The current in-memory login remains usable until the app closes. If the credential store is locked or access is denied, the app reports the problem and does not repeatedly prompt during that session. Unlock it and restart the viewer to retry restoration. No plaintext fallback is used.

Existing separate QRZ entries are migrated on first access; macOS may request permission for each old entry during this one-time step. Subsequent launches read just the shared item. macOS saves update the item in place, preserving its access permissions. Legacy copies are retained for recovery and removed when you explicitly forget the corresponding credential. For this trusted app, choose **Always Allow** in the macOS prompt to remember access. A changed app build or a locked keychain can still require authorization. [Apple Keychain access guidance](https://support.apple.com/en-gb/guide/mac-help/kychn002/26/mac/26).

### Automatic profile refresh after upload

**Refresh names and locators automatically after QSO upload** in **QRZ.com…** is enabled by default. After a confirmed manual or automatic Logbook upload (including a reported duplicate), the station is queued for a fresh XML lookup, even if its profile is already cached. Repeated callsigns are combined. Existing manual lookups finish first. The table, map and filtered ADI export receive the downloaded name and locator; the original WSJT-X log and the confirmed upload checkmark stay unchanged.

Enter your **QRZ XML username and password** in **QRZ.com…**. The Logbook API key cannot perform XML profile lookups. Keep **Save XML login securely in the system credential store** enabled to restore the login after restart without re-entering the password. The pending queue survives restart and resumes automatically after the saved XML login is restored. If no login can be restored, the QRZ lookup menu item shows the pending refresh count; open **QRZ.com…** to unlock or enter the login. Disabling automatic refresh retains the queue for later. Lookup failures pause profile refreshes without retrying the QSO upload; a new confirmed upload, changed XML credentials, or toggling the refresh option off/on retries the pending lookups. You can also download the station details manually. **Stop** pauses profile refreshes.

Names and 6/8-character locators are used when available; the QSO location still takes priority over an incompatible profile location. ADI exports retain the four-character locator rule.

## Upload to QRZ Logbook

1. Open **QRZ.com → Upload to QRZ…** (or **QRZ upload · Auto** when enabled).
2. Enter the **API Key** from the destination QRZ Logbook settings. This is separate from the XML lookup username/password. **XML Logbook Data** or a higher qualifying subscription supports uploads. Leave **Save API key securely in the system credential store** enabled to remember it.
3. Click **Check API key**. A verified key is saved securely when remembering is enabled. Enter your station callsign, matching that logbook. QSOs for a different station are rejected before sending.
4. Choose **Selected QSOs** or **Filtered QSOs**. To send the whole log, select the **All** date filter and **All bands**, then choose **Filtered QSOs**.
5. Click **Review and upload…**, check the count, station and UTC date range, then confirm.

The upload uses a snapshot of the corrected data, including temporary edits. Original log files are not changed. Results are shown per QSO: uploaded, duplicate, rejected, unknown or not sent. Duplicates are not overwritten. **Stop after current** finishes the current request and sends no further QSOs. An uncertain network result stops the batch; check QRZ before retrying because the current QSO may already have arrived.

### Automatic upload and QRZ status

After checking the API key, enable **Automatically upload new QSOs** and confirm the destination. The viewer then sends new QSOs appended to the monitored log, independently of table filters. Optionally select **Also upload existing unsent QSOs when enabling** to include the backlog. Closing the upload settings leaves automatic sending active; turning it off stops after the current request. With secure key storage enabled, the setting is restored after restarting the viewer. QRZ access is verified before sending resumes, and new unsent QSOs added while the viewer was closed are included.

The **QRZ** column shows **✓** only after QRZ confirms insertion of those QSO details. **≈** means QRZ reported an existing duplicate without overwriting it; **!** means rejected and **?** means the result is uncertain. Receipts survive restarts and are specific to the destination logbook and QSO contents. Editing a previously uploaded QSO removes its checkmark until the corrected contents are successfully uploaded.

Automatic sending pauses after rejected or uncertain requests, conflicting temporary edits, a different source log, or changes to existing source records. Previously failed or uncertain attempts require manual review and are not retried automatically. Upload progress is saved after completed batches. An interrupted request is marked uncertain and is not resent automatically after a crash. A locked credential store or failed QRZ verification keeps automatic sending inactive until access is restored.

### Secure API key storage

The Logbook API key is stored in **macOS Keychain**, **Windows Credential Manager**, or the desktop **Secret Service** on Linux. It is not written to ordinary settings, log files or upload checkpoints. The operating system may ask you to unlock or grant access to its credential store. On Linux, an available Secret Service provider is required for remembering the key; there is no plaintext fallback.

To remove the saved key, turn off automatic uploading and uncheck **Save API key securely in the system credential store**. The app removes the stored credential and disables automatic restart. You can still use the key in memory for the current session. XML logins share the protected item and are controlled independently by **Save XML login securely in the system credential store** in **QRZ.com…**. Removing either credential does not remove the other.

[QRZ Logbook API guide](https://www.qrz.com/docs/logbook/QRZLogbookAPI.html) · [XML Logbook Data subscription](https://shop.qrz.com/products/xml-logbook-data-subscription-1-year)

## Test and build

```sh
python -m unittest discover -s tests -v
pip install pyinstaller==6.22.3
python build.py
```

Builds must run on their target OS. Output is `dist/WSJTX-Log-Viewer/` (Windows/Linux) or `dist/WSJTX-Log-Viewer.app` (macOS). Distribute the complete directory, not the inner executable alone. Linux needs a graphical desktop and Qt system libraries. macOS and Windows builds are unsigned; release signing/notarization is not configured.

## GitHub downloads

**v0.3.4** also restores window size, position and the table/map divider after restart, keeping the last visible divider setting when the map is hidden. See the [release notes](docs/releases/v0.3.4.md).

Download portable apps from [GitHub Releases](https://github.com/Podly27/wsjtx-log-viewer/releases/latest): Windows x64, Linux x64, macOS Intel and Apple Silicon. Release archives appear after all platform builds and tests succeed.

Extract the full archive. On macOS, move **WSJTX-Log-Viewer.app** to Applications. On Windows, run **WSJTX-Log-Viewer.exe** inside the extracted folder. On Linux, run **./WSJTX-Log-Viewer** inside the extracted folder.

The included GitHub Actions workflow runs tests and native builds. Maintainers can publish the next release by pushing a version tag, for example `git tag v0.1.1 && git push origin v0.1.1`. Builds are unsigned; signing/notarization is not configured.

## Data and format

Online maps: © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright). Only visible tiles are requested, with an application User-Agent and a persistent cache; no bulk download or prefetch. [Tile usage policy](https://operations.osmfoundation.org/policies/tiles/).

Map data: Natural Earth 1:110m land, public domain, from https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_110m_land.geojson . ADI parsing follows length-delimited fields and EOH/EOR markers: https://adif.org/adif/ . ASCII WSJT-X logs are supported; UTF-8 and legacy Latin-1 text are accepted. This application is independent of the WSJT-X project.

---

If you enjoy WSJT-X Log Viewer, you can [buy me a coffee](https://www.buymeacoffee.com/ok2ikt). Completely optional — thanks for your support!

<a href="https://www.buymeacoffee.com/ok2ikt"><img src="docs/images/buy-me-a-coffee.png" alt="Buy me a coffee QR code" width="110"></a>

### Application updates

The packaged app checks GitHub at startup and every six hours. Use **Help → Check for updates…** to check manually. A newer stable release offers download, SHA-256 verification, installation and restart for your platform. Installation requires write access to the application folder. The previous version is retained in a `.wsjtx-update-*` folder beside the app. Logs, temporary edits, QRZ receipts and settings stay in their existing locations. Active QRZ requests must finish before installation. Source installations link to the release downloads.

### Callsign search and map colours

Use **Callsign → Search callsign…** to filter by any part of a callsign, for example `OK2` or `/P`. Search ignores letter case and combines with the selected period and band. Clear the field with its clear button to show all matching date/band results again. Live log reloads retain the search. Filtered ADI export and manual filtered QRZ uploads use the search results; automatic uploads still process all new QSOs independently of display filters.

Map markers use a fixed colour for each band in both OpenStreetMap and Offline views. The **Bands** legend shows bands with mapped QSOs in the current results. If several bands share a location, the marker is split into coloured sectors. Hover a marker to see callsigns and bands. Unrecognized or missing bands use grey.

## Live decoded stations on the map

Enable **Live decodes** and open **UDP…**. In WSJT-X, open **Settings → Reporting** and set the UDP Server address and port to match the viewer. For a single local listener, use `127.0.0.1` and port `2237` (the default). If another application already uses that port, choose a free port in both WSJT-X and the viewer, or configure the same **IPv4 multicast** group and port in WSJT-X and every listener. For example, use `239.255.0.1:2237` for a shared feed. The viewer reports bind/join errors rather than silently stealing another application's unicast feed. Enabling radio-control/Accept UDP requests is not required for this feature.

The live layer uses the **currently tuned band reported by WSJT-X Status messages**, independently of the historical log's date and band filters. The status line shows the tuned frequency, band, selected WSJT-X instance, mapped/heard counts and last decode time. For multiple WSJT-X instances, enter its exact UDP instance ID; otherwise the first instance reporting status is selected. Wait for a WSJT-X status update after enabling the feed; tuning or closing WSJT-X settings also triggers one.

Enable **Live stations only** to hide logged QSOs from the map and show only live decoded stations on the currently tuned band. This also enables live reception if needed. The QSO table, filters and ADI export are unchanged. Turn it off to show logged QSOs alongside live antennas again. This map preference is remembered after restart.

All recognizable transmitting stations are included, not only CQ calls. Live stations use small antenna markers in the band's colour. A new reception briefly brightens the antenna's signal waves, then the marker fades gradually. A subsequent decode refreshes the station's lifetime. The default is **5 minutes after the last decode**, adjustable from 1 to 30 minutes. Tuning another band switches the live layer to that band. **Callsign search** also filters live markers. Hover a live marker for the callsign, band, mode, SNR, frequency, location source and age.

Locations use decoded locators (including recently learned ones), compatible cached QRZ refinements, the current WSJT-X DX grid when applicable, or existing QRZ/logbook locations. Without an on-air locator, a usable cached QRZ profile takes priority over a historical log location. Unknown locations remain in the heard count but are not plotted. The viewer does not automatically request QRZ profiles for live decodes. Addressed callsigns are not treated as received transmitters. Unresolved hashed callsigns and unrecognized free-text messages cannot be placed reliably. Replayed messages and decodes from saved audio are excluded; low-confidence decodes are marked in their tooltip. WSJT-X Clear/Close messages clear that instance's live markers.

Live receptions are held only in memory. They do not enter the QSO table, ADI export, staged edits or QRZ upload queues. Logged-QSO map markers remain circles; live markers are small antennas with a brief signal-wave highlight. The viewer only sends protocol heartbeat acknowledgements; it never sends Reply, HaltTx, FreeText or other radio-control requests. UDP settings and the enabled state are remembered.

[WSJT-X UDP protocol specification](https://github.com/saitohirga/WSJT-X/blob/master/Network/NetworkMessage.hpp).
