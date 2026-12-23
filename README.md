# HdW Market Opportunity Explorer

**Discover market opportunities through the evolution of relationships between assets.**

The Market Opportunity Explorer is a standalone Python desktop application for
exploring market performance, relative strength, leadership rotation and recovery
within configurable cryptocurrency and equity research portfolios.

Rather than asking only whether an individual asset is rising or falling, the
Explorer helps you investigate how it is performing relative to its peers or a
benchmark, how that position is changing through time, and whether an interesting
market development is emerging.

Built with PyQt6 and pyqtgraph, it uses the public comparative and temporal
analytics of `hdw-market-data`. Its analytical memory retains earlier observations
and their context so that successive assessments can be meaningfully compared.

## What can you discover?

| Question | View |
| --- | --- |
| Which assets are leading or lagging the research portfolio, and how broad is market strength? | **Portfolio overview** |
| How have assets performed relative to one another and to a benchmark across different horizons? | **Performance comparison** |
| Is market leadership changing? Are relative leaders strengthening, weakening or emerging? | **Rotation explorer** |
| Which assets are recovering more strongly from a decline, and how far have they recovered? | **Recovery explorer** |
| How have earlier observations, their context and the available evidence developed over time? | **Analytical history** |

The Explorer provides comparative evidence for further investigation. It does not
predict future prices, prescribe investment decisions or place orders. Relative
outperformance can occur even when absolute prices are falling.

## Explore different markets

Two example research portfolios demonstrate how the same analytical approach can be
applied to fundamentally different markets.

| Portfolio | Benchmark | What it demonstrates |
| --- | --- | --- |
| **Solana Ecosystem** | SOL | Cryptocurrency rotation, emerging relative leadership, multi-provider acquisition and consistent analytical currency |
| **AI Semiconductor Sector** | SPY | Equity-sector leadership, relative performance against the broader market, completed trading sessions and metric-specific data eligibility |

The included definitions refer to hourly snapshots acquired on **19 December
2026**. These are historical examples, not current prices. The application
also supports custom research portfolios: choose instruments, their provider mappings,
a benchmark, analytical horizons and other settings, then save the definition
for subsequent use.

For the Solana research portfolio, explicit instrument mappings can draw on different
providers rather than limit the comparison to a single exchange. For equities,
analysis uses the supplied exchange-session schedule. The same application
can compare these markets in separate research portfolios without treating their
different trading calendars as interchangeable.

## Five complementary views

### Portfolio overview

See the benchmark, relative leaders and laggards, breadth and data coverage.
Distinguish a qualifying result from insufficient or missing evidence.

### Performance comparison

Compare indexed prices, absolute and benchmark-relative returns over multiple
completed-session horizons. Use the comparative charts and tables to explore
shorter-term developments in the context of longer-term performance.

### Rotation explorer

Follow relative rankings and changes in market leadership. Use **Explore
retained history** to reconstruct rolling daily or weekly rankings and
performance from retained prices, changing the ranking horizon, historical
window, benchmark or constituent selection as appropriate.

Historical reconstruction is read-only and does not issue additional provider
requests or manufacture recorded observations.

### Recovery explorer

Compare close-based drawdowns and relative recovery following market declines.
Supporting technical evidence, where available, adds context without replacing
the comparative assessment.

### Analytical history

Revisit stored observations and research portfolio revisions, including the original
source context, data-quality evidence, analytical settings and calculation
identity. A selected observation is displayed as stored, not recalculated against
today's research portfolio.

## Installation

The locally verified environment is Windows with Python 3.13. No sibling
repository checkout or installation of the private Meme Suite is required.

Run these commands in PowerShell from the Explorer folder:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Installation requires access to a package index containing the pinned
dependencies. `requirements.txt` installs `hdw-market-data==0.2.0`,
`hdw-crypto-data==0.7.0`, `hdw-stock-data==0.1.0`, `hdw-ta==0.1.0`,
`pandas==3.0.1`, `numpy==2.2.6`, `PyQt6==6.10.2` and
`pyqtgraph==0.14.0`. No dependency wheel is bundled in this repository.
This source-based distribution does not include a standalone executable or
launch script.

Use a fresh isolated virtual environment rather than relying on an existing
environment that may inherit system packages.

On other platforms, create the environment with `python3.13 -m venv .venv` and
use `.venv/bin/python` for the equivalent installation and launch commands.
Those platforms have not been verified for this release.

## Getting started

A **research portfolio** is a group of crypto assets or stocks to compare. You do not need to own the assets.

1. Launch the application and choose a research portfolio. Both **Solana Ecosystem — Crypto** and **AI Semiconductor Sector — Stocks** are available immediately. Names, asset counts and benchmarks come from their definitions. Nothing is selected automatically.
2. Use **New portfolio** to choose Crypto or Stocks and open the editor, **Open file** for a portfolio JSON file, or **Edit portfolio** for the selected definition and offline cutoff. Apply edited form fields to JSON, then **Use definition and cutoff**. **Save definition** explicitly retains a revision; cancelling the editor restores the active definition and cutoff.
3. Choose **Acquire data & analyse** for a manual provider request, or **Analyse saved CSV** for the definition's retained files and offline cutoff. With no saved result, the application explains **No observations yet**.
4. Explore the five views. **Browse observations** opens Analytical history; explicitly open a row to display its saved result. Selecting a portfolio only reads saved observations for its exact revision, using the existing cutoff/save-time/ID ordering across origins. It never acquires data or recalculates.
5. Use **Export these results** to export the displayed observation. A previewed history row and the definition used for future runs do not change the export target.

An observation saves market data and analytical results at a stated cutoff. You can reopen it later. The compact header shows displayed portfolio, saved origin, effective analytical session and primary-horizon coverage. Expand **Details** for exact cutoff, save time, revision and calculation identity. Opening historical results preserves the active definition and offline cutoff; a visible warning identifies different definitions. Observation origin and estimated source candles remain separate disclosures.

Within the editor, advanced settings such as conversion-series mappings remain available in JSON. Equity definitions require a verified explicit session calendar; included US calendars cover 2026 and 2027. IDs, JSON fields and the `universes/` directory retain their original technical names. Comparison groups remain separate for incompatible definitions. No holdings or position sizes are required.

**Acquire data & analyse** uses Binance or Coinbase for cryptocurrency and Yahoo for
equities, according to each instrument's provider mapping. It requires network
access and available provider history.

The application is **manually operated**. Nothing acquires market data on
startup, when selecting stored history, or when changing rolling chart controls.
There is no background market monitor, scheduled acquisition or automated trading.

## Analytical memory: recorded and reconstructed history

Price history describes how assets have behaved. Analytical memory adds the
ability to relate successive observations to earlier rankings, comparisons
and their original context.

The Explorer distinguishes two origins:

| Origin | Meaning |
| --- | --- |
| `RECORDED` | An observation calculated from an explicitly initiated live acquisition, with actual recording time and effective data cutoff |
| `RECONSTRUCTED` | An observation calculated retrospectively from supplied or retained historical prices |

Recorded and reconstructed observations remain in separate comparison histories.
Reconstruction does not establish that the same provider data or research portfolio
membership was available at the historical cutoff. Portfolio revisions and
analytical identities prevent incompatible observations from being silently
merged.

Observations and their definitions are stored in the application's own SQLite
database. The application has no dependency on the private Meme Suite's
databases or investment policies.

To keep a separate history, pass a database path at launch. The filename must
remain `opportunity_explorer.sqlite3`:

```powershell
.\.venv\Scripts\python.exe app.py --db .\alternate-history\opportunity_explorer.sqlite3
```

## Data quality and comparative integrity

A useful market explorer must distinguish a qualified observation from an
apparent opportunity created by incomplete or incompatible data.

- Return windows, rankings and other metrics are assessed against the evidence
  they require. A valid recent comparison can remain available even when a gap
  affects a longer analytical window.
- Missing bars, unavailable instruments and insufficient evidence remain
  visible and are not interpreted as zeros. An explicit Coinbase gap-reconstruction
  action can create a separate observation with labelled interpolated OHLC estimates;
  the original observations and raw provider inputs remain unchanged.
- Benchmark comparisons require suitable benchmark data as well as comparable
  constituent data.
- Different quote currencies are compared on an explicitly configured analytical
  currency basis using aligned conversion data where needed; stablecoin parity
  is not assumed.
- Equity analysis uses an explicit applicable trading-session schedule.
  Scheduled session completion is not proof of provider-final publication.
- Correlations, relative momentum, drawdowns and recovery are descriptive
  observations rather than predictive probabilities or trading signals.

The application cannot establish historical point-in-time market-data
availability merely by reconstructing results from later-acquired prices.
Provider outages, missing history and different market semantics may limit
available results.

## Built on the HdW analytics ecosystem

| Component | Role |
| --- | --- |
| [`hdw_crypto_data`](https://pypi.org/project/hdw-crypto-data/) | Cryptocurrency acquisition and normalised OHLCV |
| [`hdw_stock_data`](https://pypi.org/project/hdw-stock-data/) | Equity acquisition and normalised OHLCV |
| `hdw_ta` | Supporting individual time-series technical analysis |
| `hdw_market_data` | Provider orchestration, comparable observations, multi-asset and temporal analytics |
| **Market Opportunity Explorer** | Portfolio configuration, interactive visualisation, analytical memory and exports |

Generic analytical calculations are delegated to the installed market-data
package. The Explorer is a consuming application, not a second implementation
of the comparative algorithms. Its desktop interface and persistent history
remain application-owned.

## Files and storage

| Path | Purpose |
| --- | --- |
| `app.py` | Desktop interface and exports |
| `explorer_theme.py` | Explorer-owned dark palette, widget and chart presentation |
| `data.py` | Portfolio validation, CSV loading and explicit acquisition |
| `analytics.py` | Adapter to installed market-data calculations |
| `memory.py` | SQLite observations and research portfolio revisions |
| `universes/` | Saved comparison definitions |
| `data/prices/` | Included hourly OHLCV snapshots |
| `calendars/` | Explicit US equity schedules for 2026 and 2027 |
| `requirements.txt` | Pinned application and analytics dependencies |
| `LICENSE GPL` | GNU General Public License, version 3 |

The application creates `data/opportunity_explorer.sqlite3` for personal
history. This database and `.venv` are excluded from source releases.

**Export these results** creates an observation-ID subdirectory in the selected
directory containing `observation.json`, `comparisons.csv` and `summary.md`.
The JSON includes provenance and may contain local paths; review it before
sharing. Close the application before backing up its database. Keep personal research portfolio definitions,
observation histories, credentials and other private data out of public releases.

## Documentation

- [User guide](docs/USER_GUIDE.md)
- [Development guide](docs/DEVELOPMENT.md)
- [Changelog](CHANGELOG.md)
- [First release notes — v0.1.0](docs/releases/v0.1.0.md)

## License and redistribution

The Explorer includes the [GNU General Public License, version 3](LICENSE%20GPL).
Third-party dependencies and historical market-data snapshots remain subject
to their respective terms. Check those terms before redistributing dependencies
or datasets with the application.

