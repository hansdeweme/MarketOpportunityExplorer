# Development and release

## Architecture

app.py owns the Qt interface, a single-worker executor for requested work, and exports. data.py validates universes and constructs datasets from explicit sources. analytics.py delegates calculations to hdw_market_data.analytics and includes a source fingerprint in implementation context. memory.py stores append-only observations and universe revisions in dedicated SQLite storage.

Generic analytical formulas belong to the market-data package. Supply an updated wheel and requirements path when changing those formulas. The wheel version is independent of the explorer version.

## Verification

Use Python 3.13 and the README installation steps. Run `python -m pip check`. Verify both included universes offline at their configured cutoffs, then inspect the five desktop tabs. Use a temporary dedicated database to preserve personal history. Check exports include JSON, CSV and Markdown. Live acquisition is a separate manual check requiring network access.

The supplied standalone folder has no automated test suite. A check in an existing environment does not establish that a fresh install succeeds.

## Release procedure

1. Update CHANGELOG.md and versioned notes under docs/releases/.
2. Verify dependency consistency, offline calculations and application startup.
3. Include modules, requirements, wheel, universes, calendars, price snapshots and documentation. Exclude virtual environments, caches, personal databases and exports.
4. Commit reviewed source in the standalone repository and tag that commit, starting with v0.1.0.
5. Publish the GitHub release with the versioned notes. GitHub source archives require Python and dependency installation.

No project license was present in the supplied folder. The owner must select one before the project can claim an open-source license. Third-party packages and datasets retain their own terms.
