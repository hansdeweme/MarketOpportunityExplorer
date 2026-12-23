# Explorer workflow and visual validation

Validated on 23 December 2026 with Python 3.13, PyQt6 and pyqtgraph. Implementation and validation used an isolated filesystem copy under `.layout-validation/restyle`; every database was disposable. Included CSV inputs and synthetic/mocked inputs were used. No real provider requests or operational database writes were made.

## Changes

- `app.py`: explicit portfolio selection, discoverable crypto and stock examples, new/open/edit actions, cancellable class-specific creation, compact grouped header, no-observation screen, saved-observation details, and consistent research-portfolio terminology. Switching clears stale observations and chart selections immediately. Portfolio management is disabled during background operations.
- `explorer_theme.py`: Explorer-owned dark tokens, local Qt palette/styles, explicit pyqtgraph surfaces/axes/titles/grid styling, readable asset colours, and evidence-preserving selection outlines. Table direction fills and the separate fixed correlation scale use dark backgrounds with explicit readable foregrounds. Evidence warnings, tooltips, menus, progress, splitters, scrollbars, checkbox panels, editors and Raw evidence inherit the treatment.
- `README.md`, `docs/USER_GUIDE.md`: revised choose/create → observe → explore/reopen/export workflow.
- Existing UI tests updated for explicit selection, new labels and intentional palette changes. `tests/test_workflow.py` adds eight state-transition tests. `tests/test_journal.py` additionally verifies that exporting while previewing another row still exports the displayed observation.
- `tests/visual_restyle.py`: reproducible offline screenshot harness. Run only from an isolated copy; it creates disposable databases under `.layout-validation` and writes screenshots under `docs/screenshots`.

## Automated results

The original 44 tests were rerun successfully before copying the restyle into the working tree. The revised isolated copy passes **52 tests**:

```powershell
py -3.13 -m unittest discover -s tests -q
# Ran 52 tests in 24.745s — OK
```

Coverage includes fresh and populated-database startup with no selection; both actual example definitions; no-observation states; creation and cancellation for Crypto/Stocks; accepting a new definition; edit/open cancellation; file opening; switching and clearing stale results/selections; conflicting actions and failed mocked acquisition; deterministic selection across both saved origins; preserving the active definition and offline cutoff; historical preview/open behaviour; and exporting the displayed identity and its unchanged payload.

Existing numerical, comparison-chain, saved-metric, reconstruction, heatmap, recovery, chart-gap, shared visibility, actual-sample hover, date-axis, viewport and index-base tests pass. `data.py`, `analytics.py` and `memory.py` match the pre-restyle working files byte for byte. Definitions, schemas, payload contracts, formulas and policies were not changed. SQLite checks compare retained payloads before and after viewing/exporting.

## Offscreen visual checks

The initial startup/overview/performance pilot was inspected at **1280×800** and **1440×960** before extending the styling. The completed application was rendered at both sizes across all five main views and every subtab, including populated retained-history ranks and heatmap, correlations, recovery metrics, journal summary and Raw evidence. Both asset-class editors and an instrument-evidence dialog were inspected. Native checkbox checked/unchecked states and text-input focus/selection retain visible distinctions; analytical table selection uses outlines so evidence fills and hatching remain visible.

The pilot was also rendered and inspected with `QT_SCALE_FACTOR=1.5` at both logical window sizes (1920×1200 and 2160×1440 physical captures). These are **offscreen scaling checks**, not native desktop high-DPI checks.

## Native desktop checks and limitations

Native high-DPI desktop checks, native OS file pickers, multi-monitor scaling and live provider interoperability were not tested in this styling task. Explorer-owned dialogs inherit the local dark theme; native OS dialogs remain controlled by the operating system. Live acquisition progress/concurrency/failure were tested with mocks; retained CSV analysis and saved results were exercised offline.

## Screenshot gallery

| State/view | 1280×800 | 1440×960 |
| --- | --- | --- |
| Startup | [Open](screenshots/restyle/startup-1280x800.png) | [Open](screenshots/restyle/startup-1440x960.png) |
| No observations | [Open](screenshots/restyle/no-observations-1280x800.png) | [Open](screenshots/restyle/no-observations-1440x960.png) |
| Solana overview | [Open](screenshots/restyle/solana_ecosystem-overview-1280x800.png) | [Open](screenshots/restyle/solana_ecosystem-overview-1440x960.png) |
| Stocks overview | [Open](screenshots/restyle/ai_semiconductors-overview-1280x800.png) | [Open](screenshots/restyle/ai_semiconductors-overview-1440x960.png) |
| Performance | [Open](screenshots/restyle/performance-1280x800.png) | [Open](screenshots/restyle/performance-1440x960.png) |
| Correlations | [Open](screenshots/restyle/performance-3-1280x800.png) | [Open](screenshots/restyle/performance-3-1440x960.png) |
| Retained rank chart | [Open](screenshots/restyle/rotation-0-1280x800.png) | [Open](screenshots/restyle/rotation-0-1440x960.png) |
| Historical heatmap | [Open](screenshots/restyle/rotation-2-1280x800.png) | [Open](screenshots/restyle/rotation-2-1440x960.png) |
| Drawdowns | [Open](screenshots/restyle/recovery-0-1280x800.png) | [Open](screenshots/restyle/recovery-0-1440x960.png) |
| Recovery metrics | [Open](screenshots/restyle/recovery-1-1280x800.png) | [Open](screenshots/restyle/recovery-1-1440x960.png) |
| History summary | [Open](screenshots/restyle/history-0-1280x800.png) | [Open](screenshots/restyle/history-0-1440x960.png) |
| Raw evidence | [Open](screenshots/restyle/history-1-1280x800.png) | [Open](screenshots/restyle/history-1-1440x960.png) |
| Different-definition warning | [Open](screenshots/restyle/historical-definition-1280x800.png) | [Open](screenshots/restyle/historical-definition-1440x960.png) |

[Crypto editor](screenshots/restyle/solana_ecosystem-editor.png) · [Stocks editor](screenshots/restyle/ai_semiconductors-editor.png) · [Instrument evidence](screenshots/restyle/instrument-evidence.png)

150% offscreen examples: [Performance](screenshots/restyle-150percent/performance-1280x800.png) · [Stocks overview](screenshots/restyle-150percent/ai_semiconductors-overview-1440x960.png).
