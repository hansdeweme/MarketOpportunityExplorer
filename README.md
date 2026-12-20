# Market Opportunity Explorer

A standalone Python desktop app for comparing performance, leadership rotation, drawdowns and recovery across configurable market universes. Built with PyQt6 and pyqtgraph; calculations use the bundled hdw-market-data wheel.

## Install and run

Use Python 3.13. Windows is the locally verified environment. Run in PowerShell from this folder:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Installation requires a package index containing the pinned dependencies. The market-data wheel installs from `packages/`. No sibling checkout or suite installation is required. There is no bundled executable or launch script. Existing environments may inherit system packages; use the isolated environment above for a fresh installation.

On other platforms, create the environment with `python3.13 -m venv .venv` and use `.venv/bin/python`. Those platforms have not been verified here.

## Start exploring

1. Select Solana Ecosystem (SOL benchmark) or AI Semiconductor Sector (SPY benchmark).
2. Expand **Universe definition and offline cutoff** to inspect the definition and timestamp.
3. Click **Analyse CSV** to calculate from the supplied hourly snapshots.
4. Browse Universe overview, Performance comparison, Rotation explorer, Recovery explorer and Analytical history.
5. Click **Explore retained history** in Rotation explorer to reconstruct rolling ranks from retained inputs.

The included definitions identify snapshots acquired on 19 December 2026. These are historical prices. Nothing acquires market data on startup. **Observe live** explicitly requests a new snapshot from configured providers.

Offline observations are labelled `RECONSTRUCTED`; explicitly acquired observations are labelled `RECORDED`. They have separate histories. Missing data can exclude individual metrics even when shorter windows remain usable.

## Files and storage

| Path | Purpose |
| --- | --- |
| `app.py` | Desktop interface and exports |
| `data.py` | Universe validation, CSV loading and explicit acquisition |
| `analytics.py` | Adapter to installed market-data calculations |
| `memory.py` | SQLite observations and universe revisions |
| `universes/` | Saved comparison definitions |
| `data/prices/` | Included hourly OHLCV snapshots |
| `calendars/` | Explicit US equity schedules for 2026 and 2027 |
| `packages/` | Bundled market-data wheel |

The app creates `data/opportunity_explorer.sqlite3` for personal history. This database and `.venv` are excluded from source releases. Exporting writes JSON, CSV and Markdown into a selected directory. Close the app before backing up its database.

See the [user guide](docs/USER_GUIDE.md), [development guide](docs/DEVELOPMENT.md), [changelog](CHANGELOG.md) and [first release notes](docs/releases/v0.1.0.md).
