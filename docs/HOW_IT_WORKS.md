# How HeritageEdge works

This explains what the numbers mean and how the levers move them. It is written for both the MRF team and developers.

## What the tool is for

The MRF team wants to try a promo, price change or change in chain terms **before** committing to it, and see the effect on net revenue, margin and contribution. The simulator does that. The P&L page shows the same numbers as a statement, cut by chain, customer group, state, city, sales office, product category, variant, pack size and SKU.

Everything is a **monthly run-rate**. "Baseline" is the position built from your data (the average of the months you chose) with no levers set. "Scenario" is the baseline with your levers applied.

## The P&L, line by line

Calculated for every row of data (one chain and customer group, in one sales office, for one SKU), then added up:

| Line | Meaning |
|---|---|
| MRP value | units x MRP (excluding GST) |
| minus Trade margin | the chain's share of MRP, from the offer file |
| **= Gross sales** | list invoice value |
| minus Promo | the current offer from the offer file, as a share of list invoice |
| minus Other deductions | the gap between list invoice and what was actually billed (credit notes, mix, other schemes) |
| **= Net revenue** | what was billed. Ties back to the billing data |
| minus COGS | attributed from the MIS. The COGS change lever scales the whole line |
| **= Gross margin** | |
| minus Over/under | attributed from the MIS |
| minus S&D / freight | attributed from the MIS |
| **= Contribution** | gross margin less over/under and S&D / freight. This is the MIS definition (its "MC") |
| minus P&A, Interest, Marketing | attributed from the MIS |
| **= Net margin** | the bottom line |

The MIS also has FOC, notional and OI lines. They were zero or close to zero in the months checked, so the model leaves them out. If they become material, add them as cost lines (`config/attribution.csv`, `engine/data.py`).

### Where each row's terms come from

- **Units:** average monthly packs billed over the base months you ticked on the Data page.
- **MRP, trade margin, offer, GST:** the offer file, averaged over the districts a customer buys in.
- **Net price:** billed invoice value divided by packs. Because "Other deductions" is the difference between list and billed price, net revenue always ties to billing.
- **Costs:** the MIS, spread to chains. See the next section.

## How MIS costs reach each chain

The MIS has no chain column. For every SKU x sales office x customer group it takes the MIS cost and spreads it to chains. `config/attribution.csv` sets the rule for each cost line:

- `volume`: every chain pays the same cost per pack in that cell.
- `revenue`: every chain pays the same percentage of its net revenue.

Where the MIS has no figure for an exact SKU x office cell, it falls back to the SKU average and then the product-family average.

**Limit of the method:** with volume-based lines, chains differ only through their mix of SKUs and offices, not through how costly they are to serve. It is an allocation, not a measured cost to serve. Splitting S&D by drop count, say, would need route-level data.

In a scenario, volume-based lines move with units and revenue-based lines move with net revenue.

## The levers

| Lever | What it changes | Applies to |
|---|---|---|
| MRP change (%) | Shelf price and invoice price together | Selected scope |
| Extra promo discount (pp) | Added to each row's current promo rate | Selected scope |
| Trade margin change (pp) | Chain margin as a share of MRP | Selected scope |
| Other deductions and display fees (pp) | Moves the "Other deductions" line. See the note below | Selected scope |
| Volume change you expect (%) | Your own view of how many more or fewer packs the levers will sell. Default 0 | Selected scope |
| COGS change (%) | The whole COGS line, from the MIS. Use it for a milk, packing or other input cost change | Selected scope |
| S&D / freight cost (%) | The S&D line | Selected scope |

"Selected scope" means the dimensions you limit under *Apply price, promo and chain terms to*. Any dimension can be limited, and nothing selected means everything. **The simulator screen shows the selection only:** the cards, the scenario P&L and the "Where it lands" table are for the selected rows (the whole business when nothing is selected), and every lever, including the two cost levers, applies to those rows. The P&L page still shows every row: there the commercial levers apply to the selection, and the cost levers apply to everything.

**Note on "Other deductions and display fees":** in the real data this line also contains credit notes and mix effects, because it is the balancing item between list and billed price. Moving it by 1 pp changes that balancing line, which is not strictly "display fees". Treat it as "other deductions from invoice".

## Volume: your input, the model's hint, and the volume check

Volume is the one number the data cannot give us: we hold no competitor prices, seasonality or shelf data. So the levers change only what each pack earns, and **volume is an input you enter** ("Volume change you expect", default 0, limited to -50% to +100%). It scales the packs of every row in scope: `units = baseline units x (1 + volume change)`. Every line then follows the packs, as in the P&L maths above. On the P&L page, rows outside the scope keep their baseline volume.

**Model suggestion (a hint only).** For the price, promo and chain-term levers the model estimates the volume change from the elasticities in `config/assumptions.csv`, which the card shows with a "Use" button. Per row: `(1 + price change) ^ elasticity x promo ratio ^ (elasticity x PROMO_RESPONSE_BOOST) x trade and deduction push`, where the promo ratio is `1 - PROMO_PASS_THROUGH x promo drop x (1 - trade margin)`, then weighted by baseline packs over the rows in scope. The constants are at the top of `engine/simulate.py`. They are assumptions, not measurements, and the suggestion never changes any number unless you adopt it.

**Breakeven.** At the new terms, how much extra volume pays for the change? With terms fixed, every line scales with packs, so the answer is exact: `required = (baseline contribution - contribution outside scope) / contribution in scope at new terms - 1`. It needs no elasticity. The card compares it with the volume you entered. Statuses: *nothing to pay back* (no lever changes what a pack earns), *already ahead* (a negative requirement: how much volume can be lost), *needs more volume*, and *more volume will not pay it back* (contribution in scope is zero or negative). Only lines in scope can sell more, even for cost levers.

**Volume ladder.** The same scenario at volume changes of -10%, 0, +10%, +20% and +30% (`VOLUME_LADDER`), plus the value you entered, which is marked. Each row shows packs, contribution and net margin against today. It shows how much the answer depends on the volume you expect.

There is no built-in "realistic uplift" threshold; judge the breakeven against what the team has seen in past promos.

## Several periods at once

Every build is kept in its own folder, `data/periods/<months>/` (for example `2026-10` for October, `2026-11` for November so far). Building the same months again replaces that period; building another month adds one. The sidebar's old single build is moved into its folder the first time the app starts.

- A "Showing" box at the top of every page lets a person switch period. The choice is theirs alone, kept in their session; it never changes what anyone else sees.
- Someone who has not chosen sees the latest month built.
- Everything on the screen (simulator, P&L, Scenarios, Excel) is worked out on the chosen period. Saved scenarios hold only lever values, so one scenario can be opened on any period.
- The Data page has a Month tab and a Projection tab (month so far, actuals). Each has its own billing, offer files and MIS.
- Each tab keeps one offer file; a new upload replaces it. `datastore.offer_choice` says how well it fits the month being built: "exact" (its latest month is that month), "later" (the month's column is there but MRP, trade margin and GST are the file's later month) or "none" (no column for the month). The Data page shows this and offers "Add <month> offer file", which replaces the file. The file name is kept in `meta.json` `offer_file`. There is still one MIS workbook.

## Month to date, with costs from another month

The Data page can build a P&L for a month that is not finished, for example November so far.
- Tick the one month and enter the days of billing it has (for example 11). Costs come from the latest earlier month in the MIS (for example October for November) by themselves, because the MIS of a month is written at its end. A different cost month can be chosen. This also applies to a finished month whose MIS is not there yet. With several months ticked, every month must be in the MIS.
- Figures on every screen are the actual billing so far, not scaled to a month. Units are packs billed in those days; LPD divides by the days entered.
- Costs are the cost-month MIS rates (per litre, per kg or as a % of revenue, as in `config/attribution.csv`) applied to the month-to-date billing. They are a proxy: this month's real costs may differ.
- MIS-against-billing checks cannot run (the months differ) and show as skipped. Billed-price-against-offer checks still run.
- The period is recorded in `meta.json` (`period`, `costs_from`) and shown as a note on the simulator, P&L, Scenarios and Excel export.

### Full-month forecast

Every month-to-date build also appears as a second view, "Nov forecast, full month" (key `2026-11~forecast`, made in `data.reload` by `data._forecast`; nothing extra is stored on disk). It is the build's own rows with the packs scaled:

packs (forecast) = packs billed so far / days billed x days in the month

Only packs scale (a straight run-rate: no weekday, month-end or trend adjustment). Price, trade margin, promo, other deductions and the cost rates per pack are the build's own, so gross, promo, net revenue, COGS, S&D, over/under, P&A, interest, marketing, contribution and net margin all grow by the same factor (days in month / days billed), while per-pack, per-litre and percentage figures (margins, cost per litre) do not move. LPD is the same as month to date, because it divides litres by days; for the forecast it divides by the full month's days.

- The forecast is the default for someone who has not chosen a period; "Nov so far" stays one click away in the period picker and on the Data page (the Data page lists the build once, not its forecast).
- Screens, Scenarios and the Excel export say "forecast, not actuals". A finished month has no forecast.
- The forecast assumes the rest of the month sells at the pace of the days billed so far. A month-end push or a slow end is not in it. The cost rates are the cost month's, as for month to date.
- Scenarios saved against the forecast hold levers and selection only, like any other, so they open on either view.

## Scenario sheet (change many things in Excel)

On the P&L page, "Download scenario sheet" gives an Excel file and "Upload scenario sheet" reads it back, so a lot of changes can be made at once instead of lever by lever on the screen. It adds no maths (`engine/scenario_sheet.py`): each changed Scenario value is turned into the change the engine already takes for that row, and the P&L then calculates as it always does.

- **Rows sheet:** one line per row of the baseline (chain, customer group, state, city, sales office, category, variant, pack, SKU), largest baseline net revenue first. Five drivers each have a Baseline column (grey) and a Scenario column (yellow): volume ('000 L, kg counted as litres), MRP per litre ex-GST, trade margin (% of MRP), promo per litre and other deductions per litre (rupees ex-GST). The Scenario starts equal to the baseline. The team types a number, or a formula such as `=baseline*1.2`, filters to the rows they want and fills down. To the right is the row's baseline P&L (read only; litres and kg are one volume-per-day column; no packs). Everything is in litres: there are no pack or kg columns.
- **Levers sheet:** only COGS and S&D / freight change %, which stay global.
- **How a Scenario value becomes the engine's change** (`scenario_sheet.row_changes`), per row, with p = pack size in litres: volume change % = scenario / baseline - 1; price change % = scenario MRP per litre / baseline - 1; trade margin pp = scenario - baseline; then, with the invoice price per litre the engine will use after those two, promo pp = (scenario promo per litre / invoice per litre - row promo rate) x 100, and other deductions pp likewise. The engine then gives back exactly the typed promo and other deductions per litre (tested). Only a value that differs from its baseline counts; a blank cell is baseline.
- What is set on the screen when the sheet is downloaded (levers, chain / SKU / state / row adjustments, and the scope: rows outside it stay at baseline) is already in the Scenario columns. After the upload the commercial levers are zero and everything sits as per-row changes (`row` adjustments, keyed by `data.row_key`); the screen's scope is cleared because the sheet sets each row itself.
- **Limits:** one row can only move as far as the engine allows (volume -50% to +100%, MRP +/-15%, trade margin -5 to +8 pp, promo -5 to +20 pp of invoice, other deductions -3 to +6 pp). A value beyond that is brought to the limit and listed in the upload note. Rows with no known pack size have no litre figure and are skipped (counted).
- **Checks on upload:** a cell that is not a number stops the upload and names the sheet and cell; a line whose hidden Key is not in this baseline, or is outside what a KAM may see, is ignored and counted; a KAM's sheet holds only their own rows and nothing below contribution. Rows are matched on the hidden Key column, not names. The baseline columns are not read back. Formulas work because Excel stores their result when the file is saved; a file written by a program that does not calculate formulas has no results to read.
- The activity log gets "Scenario sheet downloaded" and "Scenario sheet uploaded" with counts only, never names or values.

## Saving a sheet scenario and the summary for management

After a scenario sheet is uploaded, the P&L asks for a name and an optional purpose (a note for whoever approves it) and saves it like any other scenario (always as a new one, so a same-named scenario is never overwritten; a number is added to the name). The banner keeps a "Save this scenario" button if the person chose "Not now". A saved scenario also stores the note and the period it was saved on (older ones have neither).

Every saved scenario has a summary page, `/scenarios/<id>`, linked from the Scenarios list ("Summary") and from the save dialog ("Save and view summary"). It is for someone who did not make the scenario, and prints cleanly (Print or save as PDF; the sidebar and buttons drop out and an approval block with prepared by, approved by, date and remarks appears). It shows, top to bottom: the purpose; at a glance (volume per day, net revenue, contribution, MC %, net margin against baseline); what was changed (the global levers, then for row-by-row changes how many rows each lever reaches and its smallest and largest change, and the scope); the P&L baseline against scenario with change and change %; the contribution bridge; where it lands (every affected chain, state, product category and SKU, biggest contribution change first, each table ending in a Total that equals the headline change; "rows affected" counts rows whose result moves); and the 15 rows that move most with the numbers they were given. "Download every changed row (Excel)" (`POST /api/scenarios/<id>/changes`, logged as an export) gives the full row-level detail: all nine dimensions, baseline and scenario for the five drivers, and the change in volume, net revenue and contribution. The printed PDF carries the Heritage Foods logo and a header (scenario name, print date) and a footer with page numbers.

- Worked out fresh from the data in use (`scenarios.summary`, the same engine as everywhere else), so it changes when the data is rebuilt. It is computed on the period the scenario was saved on when that period is still built, else on the period in use (the API says which).
- Who sees it follows the scenario: leadership and admin can open anyone's, a KAM only their own. A KAM's summary covers their rows and stops at contribution.
- Costs are the data's cost rates; volume is whatever the scenario sets. It is a view of a scenario, not an approval workflow: there is no status or sign-off stored.
- A scenario saved from a sheet holds one small entry per changed row, so the size limit for a saved scenario is 8 MB (it was 200 KB).

## Litres and kg

Volume is also shown as litres and kg. Each pack's size comes from its pack text (`500 ML`, `1.5 LTR`, `400 GMS`, `1 KG`, `700+700 ML`) and, for a dataset built before pack sizes were kept, from the SKU name. ML and L packs count as **litres**, GM and KG packs count as **kg**. In the data and in the Excel export they are never converted into each other: litres and kg stay in separate columns. On the simulator and P&L screens they are added into one figure, LPD, where one kg counts as one litre (a simplification: density is ignored). Quantity is packs x pack size, so it moves with the volume change just as packs do. Packs whose size cannot be read are left out of both columns, not guessed.

**Per day (LPD).** The P&L screen and the simulator show volume as one daily rate, LPD: (litres + kg) for the month divided by the days in the base months (`data.days_per_month()`: 31 for August, the average when several months are chosen, 30 for sample data). The Excel P&L keeps the monthly litres and kg columns and adds "Litres per day (LPD)" and "Kg per day (KGPD)" beside them.

## Saved scenarios

A scenario is saved on the server, under the person's login, so it follows them across browsers. What is stored is the lever values, the selection (chains, states, SKUs and so on) and the row adjustments. No result is stored: the **Scenarios** screen works out each scenario's net revenue change, MC change, MC % and volume change (LPD) fresh from today's data (`simulate.headline`, the same maths as the simulator without the bridge and breakdowns), on the rows the viewer may see. A KAM's figures stop at contribution. A scenario saved before the data was rebuilt that no longer fits shows dashes.

- **Who sees them.** Leadership and admin see everyone's. A KAM sees only their own, and cannot open anyone else's by its link either.
- **Who can change them.** The person who saved a scenario, and an admin, can rename or delete it. Anyone who can see a scenario can open it and save their own copy; saving over someone else's scenario never changes theirs.
- **Editing.** *Open and edit* loads the scenario into the simulator. Saving then updates it (your own) or makes your own copy (someone else's). *Save as a copy* is offered when editing your own. The same name saved twice by one person replaces the earlier one.
- **Old browser-saved scenarios.** The Scenarios screen offers to move them into the person's account once; the browser keeps a backup copy under `heritageedge:saved:imported`.
- **Activity log.** Saving and deleting are logged as events, never with the name, the levers or the chains.
- **Limits.** Names up to 80 characters, 300 scenarios per person, 200 KB per scenario.

## Who sees what

There are three roles. An **admin** manages users and the Data page and sees everything. **Leadership** sees all data and the full P&L. A **KAM** sees only the rows for the states and chains they are mapped to, and the P&L only down to contribution.

A KAM never sees the Data or Users pages. The simulator labels their selection "All my accounts", says costs apply to their accounts, and drops the net margin card and column. A KAM with no mapped accounts (or only clusters that match no chain) gets a plain explanation on the simulator and P&L instead of a screen of zeros.

- **Mapping.** The admin uploads the KAM sheet (State, Cluster Name, Employee ID, Employee Name, Email; one row per state and cluster) on the Users page, with a starting password. That creates a KAM per email, who must choose their own password at first login. Uploading again updates names and mappings and leaves passwords alone. The admin can also edit one KAM's mapping rows, change a role, or add a person.
- **Matching.** A mapping row matches the data rows with the same state and a chain of the same name once case, spaces and punctuation are ignored ("V-Mart" matches "V-MART"). A cluster that matches no chain is listed on the Users page, where the admin can alias it to a chain; names are never guessed. A KAM with no matching rows sees nothing.
- **Enforced on the server.** Rows are cut before any calculation, so the simulator, the P&L, the Excel export and the lists of chains, states and SKUs all hold only the KAM's own rows, and "whole business" figures are their own rows too. For a KAM, P&A, interest, marketing, net margin and NM % are removed from every answer and from the export. The screens also hide those lines, but only the server cut counts. A scope or filter that names other chains returns nothing.
- **Same numbers.** A KAM's figures equal what leadership gets by selecting the same states and chains.

## Row adjustments

Under "Where it lands", a chain, product category, SKU or state can carry its own price, promo, trade margin, other deductions and volume change (the **Adjust** button on each row). They are the five commercial levers; the two cost levers stay global.

- **Added to the screen's levers.** For a row of data, the effective lever is the screen's value plus every adjustment that matches the row (its chain, its category, its SKU, its state), then clamped to the lever's limit in `LIMITS`. Where two adjustments match one row, for example a chain and a SKU, they add up.
- **Same maths as a selection.** Adjusting promo by +3 pp on one chain gives the same numbers as selecting that chain and setting +3 pp. A test checks it.
- **Selection still decides what is shown and changed.** Adjustments only matter for rows inside the selection.
- **Per-row breakeven.** Each row group shows its own breakeven: the extra volume that brings the group's contribution back to today's at the new terms, using the same formula as the screen-level breakeven but for that group.
- **Volume ladder.** If volume is set on rows, there is no single entered figure, so the marked line is the scenario's actual overall volume change. The other lines use one volume change for every row.
- **Not modelled.** A promo on one SKU may take sales from another (cannibalisation). Each row's volume is your own estimate, so the total can be lower than the sum of the rows.
- **Where it lives.** The adjustments travel inside the `levers` value as `adjust: {dimension: {id: {lever: value}}}`. They are saved with scenarios, applied on the P&L page, and listed on the "Scenario levers" sheet of the Excel export. "Clear all row changes" and "Reset levers" remove them.

## What the simulator screen shows

The screen has a comparison at the top (**original month** and **scenario** side by side with the change: net revenue, gross margin, MC, net margin, volume per day in LPD; packs are not shown here), the **Where it lands** table and the **Scenario P&L**. The volume check panel and the contribution bridge chart were taken off the screen (the engine still computes the bridge, volume ladder and breakeven, and they are tested, but nothing on the screen shows them).

**Where it lands** shows today next to the scenario so nobody has to remember today's numbers: volume per day (LPD: litres plus kg, divided by the days in the base months) and promo as a share of the invoice price (promo / gross, the same unit as the *Extra promo discount* lever in pp), then net revenue, contribution and CM %. A row with adjustments shows its own scenario values. Colour follows the usual rule: volume up is green, promo up is red. Contribution is labelled MC here, as in the MIS. The **MC filter** shows all rows, only rows whose scenario MC is zero or more, or only rows below zero; a row whose sliders are open stays in the table even if its MC crosses zero while you drag.

## The contribution bridge

The chart on the simulator page answers "which of my changes is doing what?". It applies lever groups one at a time (price, then promo, then trade terms, then costs) **with volume held at baseline**, so each bar is a pure rate effect. Whatever remains is the **volume you expect**. The bars always add up exactly to the scenario contribution.

## Where things live

```
app.py                  Flask routes, optional login, Data page API
engine/data.py          Loads the dataset, defines the dimensions
engine/sql_source.py    Pulls billing from SQL Server
engine/prepare.py       Builds the dataset from billing + offer file + MIS
engine/datastore.py     Uploads and background jobs for the Data page
engine/simulate.py      P&L maths, levers, bridge, grouping
engine/export.py        Excel export (grouped rows you can collapse, negatives in red, flat sheet for a PivotTable)
config/                 Elasticity and cost attribution rules
sample_data/            Synthetic dataset (in git)
data/                   Real data (ignored by git)
templates/, static/     Pages, scripts, styles
tests/                  Engine and build tests, synthetic data generator
```

API (all JSON): `/api/meta`, `/api/simulate`, `/api/pnl`, `/api/export`, and for the Data page `/api/data/status`, `/api/data/upload/<offer|mis>`, `/api/data/sql/test`, `/api/data/sql/pull`, `/api/data/build`. Simulate, P&L and export take `levers`, `scope`, and for P&L and export `dims` and `filters`.

## Known limits

- Scenarios you save are stored **in your own browser**, so they are not shared with the team yet.
- Login is per person (email and password), with admins who add and disable users (the first from `manage.py create-admin`, more from the Users page, an admin account cannot be disabled or have its role changed). See `docs/DECISIONS.md`. Passwords need 10 or more characters with letters and numbers; five wrong tries lock that email for 15 minutes; a set-password link works once and expires (72 hours for a new user, 2 hours from "Forgot password"); a newer link cancels older ones.
- `python app.py` runs Flask's development server. Do not use it as a shared production deployment.
- Volume is your input. The elasticities and response constants only feed the suggestion. The rate effects are exact arithmetic on the inputs.
- Scope is the customers and SKUs present in the offer file, within Modern Formats and E-Commerce.

## Activity log

`engine/activity.py` keeps an event log in `data/users.db` (git-ignored) and the admin reads it on the Activity page (`/admin/activity`, with a CSV download). It records who did what and when: sign-ins, failed sign-ins, sign-outs, password changes, links sent, people added, enabled or disabled, role and mapping changes, KAM file uploads, cluster matches, screens opened (once per five minutes per person and screen, and only when the page was really shown), Excel exports (and whether they were limited to contribution), and Data page steps. It never records numbers (levers, prices, volumes, chain figures) or passwords; text typed into the email box that is not an email address is replaced before saving. Events older than 400 days are dropped. Nothing is logged until the first login account exists. Writing the log can never break a request: errors are swallowed.

The page shows people active this week, sign-ins, exports and failed sign-ins, active people per day, the most-used screens, one line per person (last active, sign-ins, screens, exports; a person who has never signed in is flagged) and the event list with type and person filters.

Filter use is counted too: when someone picks values in a filter (chain, state, SKU and so on) on the simulator or P&L, the browser sends only the dimension and the screen to `/api/usage`, once per dimension per screen per page load. The values chosen are never sent or stored. The Activity page shows the count per dimension, how many people used it and where, over the last 30 days.

Sliders are counted the same way: when a lever is moved away from its starting value on the simulator, the browser sends only the lever's name (once per lever per page load). The amount is never sent or stored. The Activity page shows "Sliders used" with the count and number of people per lever.

## Data checks

The Data page lists 26 integrity checks (units, coverage, MIS match, tax and offer file). They only read the data and never change a number. See `docs/DATA.md`.

Offer per base month: the build reads each base month's offer text column (average if several), not the offer file's latest-month numbers. On-invoice offers lower the invoice price; off-invoice claims are paid later and may not be in billing (a data check measures this).

MRP (New MRP only) and offer are taken per base month. The old MRP is ignored. See `docs/DATA.md`.


## Choosing P&L columns

The P&L has a "Columns" menu above the table: tick the columns to see, "Show all", or "Key lines only" (volume per day, gross sales, net revenue, gross margin, contribution and MC %, net margin and NM %). The choice is a per-person convenience kept in the browser (`localStorage`, key `heritageedge:pnlcols:v1`), not stored on the server, and at least one column always stays. It changes only what is drawn on screen: "Export to Excel" and the scenario sheet still carry every column. A KAM is only offered the columns down to contribution.

## Sorting the P&L

Click a column heading to sort by it: biggest first, again for smallest first, a third time to return to the original order (the first heading sorts by name, A to Z first). The sort orders the rows within each level, so chains are ordered among themselves and the states inside each chain among themselves; the Total row stays on top. It uses the figure on screen, so in Scenario mode it sorts by the scenario and in Change mode by the change. It affects only the screen (the Excel export keeps its own order) and resets when the page is reloaded.


## The assistant (Amazon Bedrock, or Claude or Gemini directly)

The Assistant screen is a chat that answers questions about the P&L and proposes scenarios. It is off until `BEDROCK_MODEL_ID` is
set (`docs/BEDROCK_SETUP.md`). The application runs on our own server and only the model calls go out. `LLM_PROVIDER` chooses where:
Bedrock (default), Claude through Anthropic's API, Gemini through Google's (`engine/llm.py`, `engine/llm_direct.py`, `docs/LLM_PROVIDERS.md`), or `demo`, a scripted stand-in for seeing the screen with no model (`engine/demo_llm.py`).
The chat opens as a side panel from the sidebar on every screen except the Assistant page (`templates/_chat.html`, `static/js/assistant.js`). The conversation is kept in the browser tab's `sessionStorage` only (last ten exchanges, cleared on logout or when the tab closes), so it carries across screens; the server still stores nothing. Opening a suggestion asks first if the levers being worked on are not saved.
The assistant always speaks the Converse shape; the direct providers are translated to and from it, so nothing else changes. Only Bedrock
has a guardrail; the page says where questions are sent.

**The model does not do the maths and never sees the dataset.** It is given seven tools that call the engine: `list_options`
(names of chains, states, categories and so on), `get_pnl` (baseline P&L by up to three dimensions, sorted and cut to the top
groups), `run_scenario` (levers, scope and per-chain/category/SKU/state adjustments through `simulate.simulate`: baseline against
scenario, contribution bridge, break-even), `make_chart` and `find_opportunities` (see below), `list_saved_scenarios` and `explain_saved_scenario` (`scenarios.summary`). Results are
aggregated groups in rupees lakh, litres per day and percentages, so every figure in an answer comes from the same code as the screens.

**It asks first and does not guess.** The instructions (`system_prompt`) tell the model to be sure what is being asked before it
answers: for an open question (best, quick wins, improve, weak, suggest, why) or one that leaves out the measure, scope, levers,
volume assumption or limits, it asks up to three short questions and waits, and says out loud any choice it makes for the person.
It must state only figures a tool returned, say what each figure is (baseline or scenario, which rows, units, the volume assumed),
say when the figures cannot show something (competitors, the market, forecasts) instead of filling the gap, and not speculate about
causes. This is an instruction to the model, so how well it holds is a matter for testing with the real model (see `docs/BEDROCK_SETUP.md`).

**Charts.** `make_chart` draws in the browser from engine figures; the model picks the kind and what to plot and never supplies
numbers. Kinds: `bars` (one measure by one dimension, baseline), `compare` (baseline against a scenario by group, through
`simulate.pnl`) and `bridge` (contribution steps through `simulate.simulate`, drawn as the change each step makes). Measures a KAM may
not see are refused, names resolve only among visible rows, at most three charts and 20 bars per answer, and a chart says its basis
(baseline or the scenario and its assumed volume), its unit and any cut or clamp. "Show the figures" under each chart lists the exact
numbers. The browser draws plain SVG (`static/js/assistant.js`); nothing about a chart is stored.

**Finding opportunities (the optimiser).** `engine/optimise.py` searches for the commercial moves (price, promo, trade margin,
rebate) that improve a goal the most, and `find_opportunities` hands the result to the assistant. It adds no maths of its own:
each candidate is worked out with `simulate.calc_row` and each move's break-even is `simulate.breakeven`. The moves taken together
equal `simulate.simulate` for the same per-group adjustments (tested), so a suggestion opens in the simulator with the same numbers.

**It assumes nothing about volume.** The person says how much volume changes for each lever that may move (for example price
-1.2 means volume falls 1.2 % for each 1 % price rise; promo +0.8 means +0.8 % volume for each extra point of promo). The tool
refuses to run until it has one for every such lever, even when the person told the assistant to "decide" the rest. The same response
is applied to every group and added up lever by lever, and the elasticity file (`config/assumptions.csv`) is not used at all.
The response can also differ by product category: a lever then takes `{category: number, "all_other": number}`, and every category in
the rows searched must be covered or the tool refuses and names the ones missing. When the response differs inside a group (a chain
that sells cheese and milk), each row carries its own volume, so the suggestion opens in the simulator as per-row adjustments
("rows adjusted on their own") and still matches it exactly (tested); the group's volume rule is checked on its litres in total.
So the result is only as good as the figure the person gave, and the answer says whose figure it is. A response of 0 means volume
does not move, and then the search simply pushes every lever to the end of its range, which is why the response matters.

The rest of the rules also come from the person and the tool refuses to run without them (unless they said "you decide", which is
then reported): the goal (maximise contribution in rupees, or contribution percentage without losing rupees), what to look in
(chain, state, category or SKU), which levers may move and how far (steps of 1; defaults price ±3 %, promo ±3 points, trade margin
±2, rebate ±2, always inside `LIMITS`), and how far a group's volume may fall (0 means not at all). A move counts only if the volume
change the person's response gives stays inside that rule and, by default, only if it pays at today's volume with no extra sales
(`pays_without_volume`), so the gain does not hang on the volume figure. A promo or trade-margin cut cannot go below what the group
has today.

**What it does not do.** It is a stepwise search per group (one lever at a time until nothing improves), not an exhaustive one, so
a better combination can exist. Each group is judged alone, so the moves add up exactly; plant capacity, shelf space, what a chain
will accept and competitors are not known to it. Moves that sit at the edge of an allowed range are flagged: there the range, not
the data, set the answer. A time limit (20 seconds) stops the search and says it did.

**Who may see what.** Every tool runs on the signed-in person's allowed rows. Names it can look up are only those in those rows, so a
KAM cannot learn a chain outside their accounts, and for a KAM everything below contribution is left out (and stripped again with
`strip_below_cm` as a safety net). Levers are clamped to the same `LIMITS` as the sliders and any clamping is reported to the model.

**Nothing is saved by the assistant.** A scenario it runs is handed back as levers and scope; the "Open in the simulator" button puts
them in the tab's working state (`sessionStorage`) for the person to review, change and save. The volume change in a scenario is an
assumption: the answer says which was used, and break-even (the extra volume needed to hold today's contribution) does not depend on one.

**Privacy and cost.** Questions and answers are not stored or logged. The database keeps only a per-person, per-day count of questions
and tokens (`assistant_usage`) for the daily limit (`ASSISTANT_DAILY_LIMIT`, default 100), and the activity log records an
"Asked the assistant" event with no content. Questions are limited to 1,500 characters and ten earlier messages are sent for context.
A Bedrock guardrail (prompt attacks, denied topics, sensitive information, grounding) is attached to every call when
`BEDROCK_GUARDRAIL_ID` is set; a blocked question shows the guardrail's message. AWS error text is never shown to people.

**Voice.** The page uses the browser's own speech recognition (microphone button) and speech synthesis (read answers aloud); nothing
extra is installed and no audio goes to the server.
