Task: Give the HdW Market Opportunity Explorer charts more space

Inspect the latest Explorer source and applicable AGENTS.md before making changes. Implement a focused GUI layout improvement in the standalone PyQt6 application.

Problem
The application already has five main tabs, but several pages stack graphs, tables, controls and explanations vertically. This leaves too little room for graphs. The universe editor also expands above the entire analytical workspace.

Keep the five main tabs and reuse existing widgets, rendering functions and callbacks wherever possible.

Required changes

1. Performance comparison
Introduce subtabs:
- Indexed performance
- Relative wealth
- Return heatmap
- Correlations

Give each graph the full available content area within its subtab. Move the existing correlation matrix into its own subtab, removing its expandable group wrapper if unnecessary.

2. Rotation explorer
Introduce subtabs:
- Rank chart
- Metrics
- Historical heatmap

Keep the existing stored-observation and reconstructed-history functionality. Clearly identify which evidence is displayed.

Place the historical exploration controls where they are relevant, without consuming space on unrelated pages. Put constituent selection in a collapsible side panel or equivalent compact control. Preserve its existing effect on performance and recovery charts.

Preserve a clear distinction between the stored observation’s benchmark and any alternative benchmark selected for reconstructed rankings.

3. Recovery explorer
Introduce subtabs:
- Drawdown chart
- Recovery metrics

Give the graph the full available content area. Retain all existing metrics and eligibility information.

4. Universe editing
Move the existing universe definition form, advanced JSON and offline cutoff controls into a separate dialog opened through a clearly labelled “Edit universe” action.

Preserve existing new/open/edit/apply/save behaviour and validation. Keep the offline cutoff easy to find and edit before Analyse CSV. Closing or cancelling the dialog must not save a universe revision or start analysis.

Reuse the current editor logic; avoid introducing a new configuration model.

5. Header and context
Reduce the permanent header height and simplify the toolbar.

Keep the selected universe and manual analysis actions readily accessible. Display a compact, readable context strip with:
- Observation origin
- Effective cutoff
- Benchmark
- Primary-horizon coverage

Keep full revision, calculation identity, provenance and exclusion details accessible in the existing evidence/history views. Preserve the distinction between the active definition and a displayed historical observation.

6. Analytical history
Use a draggable splitter between the observation list and detailed evidence. Choose useful initial proportions so the details do not unnecessarily squeeze the list.

Layout expectations
- Graphs receive most of the available space.
- Controls and labels remain usable at 1280×800 and 1440×960 with normal Windows scaling; check higher scaling where available.
- Long labels, legends and tables must not force excessive window width.
- Preserve missing-data gaps, axis semantics, rank 1 at the top, legends and existing tooltips.
- Keep related controls close to their results.
- Avoid cosmetic redesign, new dependencies or unrelated refactoring.

Boundaries
- Make changes only to the standalone Explorer.
- Do not change hdw_market_data, analytical formulas, public APIs, observation contracts, database schema or comparison identities.
- Preserve RECORDED and RECONSTRUCTED separation and immutable historical evidence.
- Support both cryptocurrency and equity universes.
- All acquisition and analysis remain explicitly manual.
- Do not add scheduling, automatic refresh, crash activation or trading.
- Do not modify the operational database, migrate data, replace the accepted package wheel, deploy or publish.

Validation
Use an isolated working copy and disposable database copied from the Explorer store where needed. Never run validation against the operational database.

Check both configured universes and all five main tabs:
- Subtabs render existing results correctly.
- Charts expand when the window is resized.
- Universe editing, offline cutoff and save behaviour remain correct.
- Selecting a historical observation displays its original stored results.
- Reconstructed history still uses retained inputs without acquisition or persistent observation writes.
- Constituent focus and benchmark labelling remain correct.
- Existing exports retain their content and behaviour.

Run relevant available checks. Add only focused tests justified by changed behaviour. Distinguish newly performed validation from accepted historical test results; do not claim unavailable tests were run.

Deliver
- Implement the changes.
- Briefly describe the final layout and files changed.
- Provide screenshots of representative populated Performance, Rotation and Recovery pages from the isolated copy.
- Report validation performed and any remaining limitations.

Stop when these layout improvements are complete. Do not expand the task into analytical or architectural changes.