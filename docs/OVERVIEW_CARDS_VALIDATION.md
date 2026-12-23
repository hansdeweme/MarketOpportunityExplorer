# Compact overview cards and hover help

## Cause and fix

The oversized element was Qt's floating `QTipLabel`, not an in-layout explanation. The metric labels used unscoped inline font styles. A tooltip opened over a value inherited its **28px** display font. Every card label also appended the complete shared coverage explanation (including any instrument exclusions) to its description. Repeated hovering reproduced approximately **1,148–1,171 × 168px** tooltips. Card and table geometry did not change; the oversized floating window covered content.

The card label styles now target each label's object name. A separate, Explorer-owned `Qt.ToolTip` window uses a scoped 13px dark style, plain text, natural wrapping, a maximum width of 360 logical pixels, and content-driven height (65–82px for the supplied examples). It has no expanding layout policy or excessive minimum height. Font and padding are polished before measuring, preventing first-entry clipping. Showing one card's help dismisses any previous card popup, including when scaled pointer leave events arrive late.

Card explanations are concise. Complete coverage and exclusions remain available through the existing period tooltip and instrument evidence. Cards support Tab focus, expose their name/value and description to accessibility APIs, show the same floating help on focus, and dismiss it with Escape or focus/hover exit. Tooltips never enter the overview layout.

The normal cards measure **78px instead of 128px**, a **39.1% reduction**. Changes prioritize padding and spacing: card stylesheet padding 10→0px, layout vertical margins 10→2px, layout spacing →0px. Values remain prominent at 26px (previously 28px); labels and descriptions retain their 15px/13px fonts. Heights are not fixed: long labels wrap naturally, and all three cards share the same row height without clipping.

## Focused validation

Validation used an isolated filesystem copy under `.layout-validation/compact-cards`, disposable SQLite databases, and the supplied retained crypto/equity CSV inputs. No provider requests, operational database writes, deployment or migrations were performed.

- Both actual portfolios at **1280×800** and **1440×960**, before and after the change.
- Three entry/exit cycles over each card's heading, value and description at every configuration; assertions compare all card rectangles and the table rectangle before/after hover.
- Direct repeated moves between cards, asserting that only one help popup is visible.
- Keyboard focus, accessible name/description, Escape dismissal, and dismissal when results are rendered again.
- Bounded tooltip width, final font, plain-text mode and exact content-driven height, including first entry.
- Longer wrapping labels and **Unavailable** values at both window sizes; equal card heights and label height-for-width checks confirm no clipping. These are presentation-only stress cases, not changes to stored analytical evidence.
- Offscreen **150% scaling** at both logical window sizes, including repeated hover and keyboard checks. Saved captures are 1920×1200 and 2160×1440 physical pixels. The focused automated test passes at 150%.
- **53 tests pass** in the isolated copy, including all 52 previous numerical, stored-evidence, workflow, history/export and chart tests plus the new focused card regression.

**Native desktop checks:** not performed. The scaled checks use Qt's offscreen platform, not a physical high-DPI monitor. Window-manager tooltip placement and multi-monitor transitions remain unverified on an actual desktop.

## Files changed

`app.py` (compact cards and isolated keyboard/mouse help), `explorer_theme.py` (scoped tooltip style), `tests/test_overview_cards.py` (focused regression), and `tests/visual_overview_cards.py` (offline reproducer). Other theme rules, analytics, observation contracts and stored evidence remain unchanged.

## Before/after screenshots

Screenshots with tooltips composite the real floating tooltip window at its actual position over the application capture; it is not part of the application layout.

| Portfolio / window | Before | After | Before tooltip | After tooltip |
| --- | --- | --- | --- | --- |
| Crypto · 1280×800 | [Open](screenshots/overview-cards/before/solana_ecosystem-1280x800.png) | [Open](screenshots/overview-cards/after/solana_ecosystem-1280x800.png) | [Open](screenshots/overview-cards/before/solana_ecosystem-1280x800-tooltip-0.png) | [Open](screenshots/overview-cards/after/solana_ecosystem-1280x800-tooltip-0.png) |
| Crypto · 1440×960 | [Open](screenshots/overview-cards/before/solana_ecosystem-1440x960.png) | [Open](screenshots/overview-cards/after/solana_ecosystem-1440x960.png) | [Open](screenshots/overview-cards/before/solana_ecosystem-1440x960-tooltip-2.png) | [Open](screenshots/overview-cards/after/solana_ecosystem-1440x960-tooltip-2.png) |
| Stocks · 1280×800 | [Open](screenshots/overview-cards/before/ai_semiconductors-1280x800.png) | [Open](screenshots/overview-cards/after/ai_semiconductors-1280x800.png) | [Open](screenshots/overview-cards/before/ai_semiconductors-1280x800-tooltip-1.png) | [Open](screenshots/overview-cards/after/ai_semiconductors-1280x800-tooltip-1.png) |
| Stocks · 1440×960 | [Open](screenshots/overview-cards/before/ai_semiconductors-1440x960.png) | [Open](screenshots/overview-cards/after/ai_semiconductors-1440x960.png) | [Open](screenshots/overview-cards/before/ai_semiconductors-1440x960-tooltip-2.png) | [Open](screenshots/overview-cards/after/ai_semiconductors-1440x960-tooltip-2.png) |

Additional examples: [Long labels and unavailable values](screenshots/overview-cards/after/solana_ecosystem-1280x800-long-unavailable.png), [150% tooltip](screenshots/overview-cards/after-150percent/ai_semiconductors-1280x800-tooltip-0.png). Each screenshot folder also contains measured card and tooltip dimensions in `measurements.json`.

To reproduce current screenshots from an isolated working copy:

```powershell
py -3.13 tests/visual_overview_cards.py
py -3.13 -m unittest discover -s tests -p test_overview_cards.py -v
# Optional offscreen scaling:
$env:QT_SCALE_FACTOR='1.5'
$env:CARD_PHASE='current-150percent'
py -3.13 tests/visual_overview_cards.py
```
