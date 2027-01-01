# HeritageEdge: context for AI assistants

Flask app for the MRF (Heritage Foods, dairy FMCG) team. Humans: `README.md`. **Start with `docs/STATUS.md`** (state, what is left, how we work). Figures are monthly run-rates in rupees; with no real data built it runs on synthetic `sample_data/`.

Screens: `/` promo simulator (levers, scope, KPIs, breakeven, volume ladder, bridge, per-row adjustments); `/scenarios` every saved scenario (search, sort, open to edit, copy, rename, delete); `/pnl` P&L (net revenue to net margin, any grouping, drill-down, Excel, scenario sheet to download, edit and upload back); `/data` build the dataset from SQL volumes + offer file + MIS (admin only); `/admin/users` and `/admin/activity` (admin only); login pages.

## Confidential data: the one rule

Real chain-wise prices, offers, volumes and costs must never reach git.
- Git-ignored: `data/` (dataset, uploads, SQL cache, `users.db` accounts and activity log, `login_chains.txt`, `secret.key`), `.env`, `*.xlsb`, `*.xlsx`. Safe: `sample_data/`, `config/`, `engine/sql/billing.sql` (table names only).
- Never put real chain names, prices, volumes or costs in code, tests, docs, commits or screenshots. Tests use `tests/synth.py`; example emails are `example.com`.
- Never print or log `SQL_PASSWORD` (`sql_source._clean()` scrubs it) or `SMTP_PASSWORD`. Set-password links go only to the admin or the person they belong to.
- `app.py` will not listen beyond this computer until an admin exists (`python manage.py create-admin`).

## Commands

`pip install -r requirements.txt`, `python app.py` (http://localhost:5000), `python -m pytest -q` before every commit. SQL Server needs `pyodbc` and the ODBC driver; copy `.env.example` to `.env`.

## Architecture

- `engine/data.py`: loads every build in `data/periods/<key>/` (else `sample_data/rows.csv`) as a `Dataset`; `data.ROWS`, `META`, `OPTIONS` and so on answer for the period the request chose (`data.use`, set per person from `session['period']` in `app.py`), so never copy them at import time and never assume one dataset; one row per chain x customer group x sales office x SKU; dimensions in `DIM_DEFS`.
- `engine/sql_source.py` + `sql/billing.sql` (output columns are a tested contract) -> `data/billing.csv`; `engine/prepare.py` builds `rows.csv` from billing + offer file + MIS and writes `meta.json` (quality report, MIS reconciliation); `engine/datastore.py` runs uploads and jobs.
- `engine/simulate.py`: all maths (`calc_row`, `simulate`, `pnl`, `bridge`); `Levers` frozen dataclass, `LIMITS` clamps input; functions take `allowed` rows; `strip_below_cm` and `BELOW_CONTRIBUTION` for KAMs.
- `engine/export.py` Excel; `engine/scenario_sheet.py` the download-edit-upload sheet (Levers for COGS / S&D + one Rows sheet with Baseline and Scenario columns in litres and rupees per litre; each changed Scenario value is turned into the lever changes the engine already takes, as a per-row `row` adjustment keyed by `data.row_key`; no new maths); `engine/scenarios.py` saved scenarios; `engine/users.py` accounts, tokens, lockout, KAM scope, aliases; `engine/access.py` KAM sheet import and `allowed_indices`; `engine/llm.py` (provider switch: Bedrock, Claude or Gemini directly, or `demo` = `demo_llm.py`, a script that calls the real tools; `llm_direct.py` translates) + `engine/bedrock.py` + `engine/assistant.py` the chat assistant (Converse shape, Bedrock guardrail when on Bedrock; seven read-only tools (incl. `make_chart`, `find_opportunities` over `engine/optimise.py`) over `simulate` / `scenarios`, run on the person's allowed rows; proposals are levers to open in the simulator, never saved; no content stored); `engine/mailer.py`; `engine/network.py` login picture; `engine/activity.py` activity log.
- `app.py`: thin routes, login, CSRF, `log(...)`. Keep logic in `engine/`.
- `config/assumptions.csv` elasticities (volume suggestion only; volume is a user input); `config/attribution.csv` spreads each MIS cost per pack or as % of revenue.
- Front end: plain JS, one CSS file, no build. `static/js/common.js` has lever defs (`GROUPS`), presets, selectors, formatting, `window.HE`, and `HE.download` / `HE.uploadFile`, which show a progress box (preparing, downloading, uploading, reading) for any slow file transfer: use them for new downloads and uploads.

## Conventions

- UI copy: plain, specific, sentence case; no all-caps labels, no arrows on buttons. Money in crore (Cr) and lakh (L); tables in rupees lakh.
- Colour carries meaning: green good, red bad; cost lines use inverted colouring (`goodUp` in `simulator.js`, `pnl.js`).
- Roles: admin; leadership (all data); KAM (own state + chain rows, P&L to contribution only). A route that returns numbers gets `allowed` rows and strips below-contribution keys for a KAM; Data and Users are admin only. A route that exports data or changes access calls `log(...)`. The activity log holds events only: never numbers, lever values, chosen chain names or passwords.
- The simulator reports the selected rows only and every lever applies to them. On the P&L the cost levers (COGS, S&D) apply to all rows; other levers respect scope. Row adjustments (`adjust` in levers) add the five commercial levers per chain, category, SKU or state, or per single dataset row (`row`, set from the scenario sheet).
- The assistant (`engine/assistant.py`): the model never does maths or sees the dataset, so a new tool must return aggregated figures from `simulate` on `ctx.allowed` rows, drop below-contribution keys for a KAM, resolve names only among visible rows, and never save anything; chart numbers and found opportunities come from the engine, never from the model; `optimise.py` reuses `calc_row` and `breakeven`, must not grow its own maths, and must never assume volume: the person supplies the response per lever (the elasticity file is a hint on the simulator only). The prompt makes it ask before answering open questions and never guess. Questions and answers are never stored or logged on the server (`assistant_usage` holds counts only); the browser tab keeps the last exchanges in `sessionStorage` for the side panel and clears them on logout. The chat is one partial (`_chat.html`) used by the panel in `base.html` and the Assistant page, never both at once. Off until the chosen provider is set up (`LLM_PROVIDER`; `docs/BEDROCK_SETUP.md`, `docs/LLM_PROVIDERS.md`); a direct provider sends figures outside the company, so real data only after IT approves it; API keys only in `.env`, never printed, logged or put in an error.
- Contribution = gross margin - over/under - S&D (MIS "MC"). Net margin = contribution - P&A - interest - marketing.
- Every maths change needs a test (`tests/test_engine.py`, or `test_prepare.py`) and a `docs/HOW_IT_WORKS.md` update. Adding a lever touches engine, `common.js`, `export.py`, tests, docs (see `CONTRIBUTING.md`).
- CSS rules must be scoped to their page; an unscoped table rule once broke the P&L first column.
- Form POSTs need the CSRF token; `/api/*` JSON relies on SameSite=Lax.

## Gotchas

- Several periods are kept (Oct, Nov so far...). Someone's chosen period is their own (session); a background build can finish while they work, so read `data.*` inside the request, and `simulate.base_metrics()` (not a stored list) for baselines. Each Data tab keeps one offer file (a new upload replaces it); `datastore.offer_choice` reports how well it fits the build month; name kept in `meta.json` `offer_file`.
- The Data page has two tabs, Month and Projection, each with its own uploads and billing (`datastore.root(space)`: `data/` and `data/projection/`). Projection builds the running month so far.
- Month to date build: one base month, `mtd_days`, optional `cost_month` (MIS of another month supplies cost rates). Figures are actuals so far, not scaled; `data.reload` also derives a full-month forecast dataset (`<key>~forecast`, packs x days in month / days billed, `data._forecast`) that is the default view, with `period.forecast` set; `meta.json` `period` drives labels (`HE.lakhUnit`, `HE.showPeriod`) and `days_per_month()`. MIS-vs-billing integrity checks are skipped when costs come from another month.
- MIS is cut to the base months (`pick_mis_months`); never average MIS costs over months billing does not cover (once overstated net margin by ~3 points). Month column found by header or `MIS_MONTH_COLUMN`.
- The contribution bridge holds volume at baseline for rate steps; the volume entered is the remainder; it must reconcile to the scenario total (tested).
- "Other deductions and display fees" is the gap between list invoice and billed price (credit notes, mix, schemes), not only fees.
- Saved scenarios live on the server (`engine/scenarios.py`, table in `users.db`): levers, selection and row adjustments only, never results. Leadership and admin see everyone's; a KAM sees only their own; only the owner or an admin can rename or delete. Results on the Scenarios list are computed fresh with `simulate.headline` on the viewer's allowed rows; a scenario also keeps an optional `note` (purpose) and the `period` it was saved on, and `/scenarios/<id>` is its printable summary (`scenarios.summary`, `static/js/summary.js`), computed on the saved period for the viewer's allowed rows. Old browser-saved ones are imported once from the Scenarios page. The working state of the simulator (current levers) is browser `sessionStorage`, per tab: opening the app afresh starts at the baseline with no scenario, and the simulator-to-P&L handoff works within a tab. The P&L opens on Baseline. Whether the work is saved is a canonical snapshot kept per tab (`HE.markSaved` / `HE.fingerprint` in `common.js`); every place that saves a scenario (simulator, P&L after a sheet upload) must call `HE.markSaved(state)`, or the simulator asks to save again. Leaving the simulator with levers that are not saved asks first (menu links get a Save / Leave / Stay dialog; closing or reloading the tab gets the browser's own prompt); `Open in P&L` is exempt (`data-keep-state`).
- Billing SQL misses pack formats like `700+700 ML`; `prepare.py` recomputes them. Volume units: ML/L as litres, GM/KG as kg, never converted in the data or Excel; the simulator and P&L screens add them into one LPD figure (1 kg = 1 litre).
- Google Fonts load from a CDN; falls back to system fonts offline.
- Flask dev server only; do not expose it as shared production hosting.

## More

`docs/STATUS.md` (handoff), `docs/HOW_IT_WORKS.md` (formulas, who sees what, activity log), `docs/DATA.md` (pipeline), `docs/DECISIONS.md` (why, open questions), `docs/ROADMAP.md` (next), `docs/ERROR_REGISTER.md` (what can make the numbers wrong, in fix order).
