# User guide

## Analysis and history

**Analyse CSV** reads the universe's CSV files at the displayed offline cutoff. **Observe live** requests data once at the acquisition cutoff; it does not enable market polling. Providers are Binance and Coinbase for crypto, and Yahoo for equities.

**Explore retained history** uses retained observation inputs without acquiring data or writing rolling samples to memory. Choose a ranking horizon, history length, daily or weekly sampling, benchmark and absolute or benchmark-relative mode. Missing ranks stay missing. Inspect instrument evidence for window eligibility and exclusions before interpreting comparisons.

Analytical history displays persisted observations. The database stores immutable observations and universe revisions, deduplicates equivalent observations, and separates recorded from reconstructed histories. A fresh source installation starts without the original author's database; use Analyse CSV to create an offline observation.

**Export observation** creates an observation-ID subdirectory containing `observation.json`, `comparisons.csv` and `summary.md`. JSON includes provenance and may contain local paths; review it before sharing.

## Configure a universe

Use **New universe** or open an existing JSON definition. Edit the form, click **Apply fields to definition JSON**, then **Save definition**. Included definitions provide complete examples.

- Supply an ID, name and 2 to 50 instruments with unique uppercase symbols.
- The benchmark must be a configured member, or null for absolute comparison.
- Horizons are completed-session counts from 1 to 365; the primary horizon must be one of them.
- Lookback is 1 to 365 calendar days; correlation window is 5 to 365 completed sessions.
- Instruments require symbol, provider, market and metadata for asset_class, quote_currency, price_basis and calendar. Offline analysis also requires a csv path.
- Members must share asset class, calendar and price basis. Crypto uses 24/7-UTC and raw prices. Live backends currently support raw prices.
- Mixed quote currencies require an explicit analytical_currency and a direct conversion series for each other currency. No implicit inversion is performed.
- Optional weights must cover every member, be nonnegative and sum to one.

CSV inputs require `open_utc`, `open`, `high`, `low`, `close` and `volume`. Timestamps must be timezone aware, ordered and unique. Prices must be finite and positive with valid OHLC bounds. Invalid inputs are not silently repaired.

Equities require an explicit schedule with open_utc, close_utc and session columns, provenance and declared coverage. Included schedules cover 2026 and 2027 with shortened final hourly bars. Requests outside coverage require a suitable schedule; changing coverage labels alone does not supply missing sessions.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Import fails | Use the environment's Python and install requirements from the repository root. |
| Pinned dependency unavailable | Check package-index access and availability of that exact version. |
| Calendar coverage exceeded | Check cutoff, requested lookback and actual schedule coverage. |
| Missing ranks or metrics | Inspect metric eligibility, required-window evidence and CSV gaps. |
| Live instrument unavailable | Verify provider market identity and access, or use Analyse CSV. |
| Database rejected | Use a dedicated file named opportunity_explorer.sqlite3, never a suite database. |

For separate history, run `python app.py --db <directory>/opportunity_explorer.sqlite3` with the environment's Python. Close the app before backing up the database.
