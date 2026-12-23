# Development and release

## Architecture

app.py owns the Qt interface, a single-worker executor for requested work, and exports. explorer_theme.py owns local widget and chart presentation. data.py validates universes and constructs datasets from explicit sources. analytics.py delegates calculations to hdw_market_data.analytics and includes a source fingerprint in implementation context. memory.py stores append-only observations and universe revisions in dedicated SQLite storage.

Generic analytical formulas belong to the market-data package. Supply an updated wheel and requirements path when changing those formulas. The wheel version is independent of the explorer version.

## Verification

Use Python 3.13 and the README installation steps. Run `python -m pip check`. Verify both included universes offline at their configured cutoffs, then inspect the five desktop tabs. Use a temporary dedicated database to preserve personal history. Check exports include JSON, CSV and Markdown. Live acquisition is a separate manual check requiring network access.

Run the automated suite from the repository root:

```powershell
py -3.13 -m unittest discover -s tests -v
```

Tests use disposable databases under `.layout-validation/` and retained or mocked inputs. Do not validate against `data/opportunity_explorer.sqlite3`, which contains personal observation history. The suite currently contains 53 tests covering numerical presentation, immutable evidence, background work, workflow, chart behaviour and overview-card help. A check in an existing environment does not establish that a fresh install succeeds.

`tests/visual_restyle.py` and `tests/visual_overview_cards.py` reproduce offline screenshots. Run these from an isolated working copy; they write disposable validation files and screenshots. Published validation reports and their screenshot galleries are in `docs/RESTYLE_VALIDATION.md` and `docs/OVERVIEW_CARDS_VALIDATION.md`. Offscreen checks are distinguished from native desktop checks in those reports.

## Folder conventions

- Application modules and dependency requirements stay in the repository root.
- `tests/` contains automated checks and visual reproduction scripts.
- `docs/` contains user/developer documentation and validation reports; `docs/design/` retains design briefs, and `docs/screenshots/` holds documented visual evidence.
- `universes/`, `calendars/` and `data/prices/` contain the supplied research definitions and retained example inputs.
- `data/opportunity_explorer.sqlite3` and `exports/` hold local observation history and exports; both are excluded from Git.
- `.layout-validation/`, Python caches and test temporary directories are generated scratch material and may be removed after validation.
- `.local/reference/` holds private handover material and original source archives. It is intentionally excluded from Git and source releases.

## Release procedure

1. Update CHANGELOG.md and versioned notes under docs/releases/.
2. Verify dependency consistency, offline calculations and application startup.
3. Include modules, requirements, wheel, universes, calendars, price snapshots and documentation. Exclude virtual environments, caches, personal databases and exports.
4. Commit reviewed source in the standalone repository and tag that commit, starting with v0.1.0.
5. Publish the GitHub release with the versioned notes. GitHub source archives require Python and dependency installation.

The repository includes the GNU General Public License, version 3, in `LICENSE GPL`. Third-party packages and datasets retain their own terms.
