# WSJT-X Log Viewer

English desktop viewer for Windows, Linux and macOS. Reads your **live `wsjtx_log.adi` directly**, checks changes every second, and reloads complete QSOs automatically. No import database or upload. Your source log is never written by the viewer.

## Features

- Light / Dark / System appearance selector, remembered across launches; System follows live OS appearance changes.
- Sortable QSO table with callsign, UTC date/time, band, frequency, mode, reports and grid.
- Today / Last 7 days / Last month / Last year / All and a band selector.
- Resizable window with a bottom-right resize grip and compact controls.
- Four-character Maidenhead labels at station markers; an optional grid overlay reveals four-character squares when zoomed in (up to 64×).
- Proportional offline world map with mouse-wheel zoom, +/− buttons, drag-to-pan and Reset, plus an on/off switch and callsign tooltips. Positions use Maidenhead grid centres; QSOs without valid grids remain in the table.
- Export the current filtered/sorted snapshot as ADI, preserving all original fields and type indicators, including unknown application fields.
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

Choose **Choose log…** once and select the active WSJT-X log. Common default paths are checked automatically:

- Windows: `%LOCALAPPDATA%\WSJT-X\wsjtx_log.adi`
- Linux: `~/.local/share/WSJT-X/wsjtx_log.adi`
- macOS: `~/Library/Application Support/WSJT-X/wsjtx_log.adi`

WSJT-X instances/custom configurations can use other directories; select the actual file. A partial trailing QSO is withheld until `<EOR>` is written. Filters remain selected on reload.

Dates are UTC. Last 7 days includes today and six preceding dates. Last month/year are rolling calendar windows including both endpoints (month-end clamped). All includes undated records; date filters exclude them and future dates. Bands come from the log's BAND field.

## Test and build

```sh
python -m unittest discover -s tests -v
pip install pyinstaller==6.22.3
python build.py
```

Builds must run on their target OS. Output is `dist/WSJTX-Log-Viewer/` (Windows/Linux) or `dist/WSJTX-Log-Viewer.app` (macOS). Distribute the complete directory, not the inner executable alone. Linux needs a graphical desktop and Qt system libraries. macOS and Windows builds are unsigned; release signing/notarization is not configured.

## GitHub downloads

The included workflow tests and builds Windows x64, Linux x64, macOS Intel and Apple Silicon. Push to main for downloadable Actions artifacts. Push a version tag after connecting a GitHub repository to publish downloadable GitHub Release archives:

```sh
git remote add origin https://github.com/YOUR_ACCOUNT/wsjtx-log-viewer.git
git push -u origin main
git tag v0.1.0
git push origin v0.1.0
```

Cross-platform workflow builds have not run until the repository is pushed. Local validation covers the current macOS host only. No signing certificates or credentials are included.

## Data and format

Map data: Natural Earth 1:110m land, public domain, from https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_110m_land.geojson . ADI parsing follows length-delimited fields and EOH/EOR markers: https://adif.org/adif/ . ASCII WSJT-X logs are supported; UTF-8 and legacy Latin-1 text are accepted. This application is independent of the WSJT-X project.
