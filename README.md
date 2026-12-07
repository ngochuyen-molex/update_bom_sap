# bom - SAP BOM / routing / production version automation

Python SAP GUI scripting (`win32com`) for plant **1901**: create and change BOMs (CS01 / CS02),
assign BOM components to routing operations (CA02) and create production versions (MM02), driven
by Excel workbooks. Some data (routings, alt BOMs, work centers, current allocation, production
versions) is read from Snowflake (`MLX_DATALAKE.MLX_SAP_ECC`); everything written goes through the
SAP GUI.

> **Close the workbook in Excel before every run.** Results are written into it while the run goes
> on. If it is open, the run asks `[s]` save your edits + close it in Excel / `[r]` retry / `[q]`
> stop. On `[q]` the run stops at once, so no SAP work is left unrecorded.

## Setup (once)

```powershell
cd C:\Users\nguyeb3\Downloads\SAP_automation\bom
pip install -e .[sap,dev]          # once: then the command is `bom` in any terminal
```
No virtual environment: this installs into your normal Python, so nothing to activate per terminal.
(Optional, as in ROUTING: a venv outside Downloads keeps the packages apart, but then every new
terminal needs `...\Scripts\Activate.ps1` first.)

**Why `pip install`:** the code is in `src/bom/`, not in the folder you run from, so Python can't find
`bom` on its own (`No module named 'bom'`). `pip install -e .` registers the package in your Python:
- `-e` (editable) links to `src/` instead of copying, so code edits work at once - no reinstall
  (only again after changing `pyproject.toml` or on a new Python install);
- `[sap,dev]` adds the extras: `pywin32` (SAP GUI scripting) and `pytest` (tests);
- it creates the `bom` command (= `python -m bom.cli`), usable from any folder.

Without installing: `$env:PYTHONPATH = 'src'` in the repo folder, then `python -m bom.cli ...`
instead of `bom ...` (pywin32 still needed: `pip install pywin32`). `bom --help` /
`bom <command> --help` list everything.

Needs SAP Logon (M04) with **SAP GUI scripting enabled**. Snowflake may open a browser window for the
login - that's normal.

## The chain: create BOM -> assign components -> production versions

One workbook (e.g. `CREATE_BOM.xlsx`):

```
CREATE_BOM.xlsx
  Sheet1               you: the BOMs to create; phase 1 writes STATUS / MESSAGE / Created Alt BOM
  Routing Result       phase 2: one row per routing x new alt BOM
  Prod Version Result  phase 3: one row per routing x new alt BOM
  Plan, Run log        phase 1: what was planned / done per BOM
```

| Phase | Command alone | SAP | Snowflake | Takes | Writes |
|---|---|---|---|---|---|
| 1 Create BOM | `bom create FILE` | CS01 | no | `Sheet1` | result columns in `Sheet1` |
| 2 Assign components | `bom assign FILE` | CA02 | routings + op 0030 WC | `Sheet1` SUCCESS rows (new alt BOM) | `Routing Result` |
| 3 Production version | `bom versions FILE` | MM02 | no | `Routing Result` (assigned) | `Prod Version Result` |

```powershell
bom chain "C:\Users\nguyeb3\Downloads\CREATE_BOM.xlsx" --dry-run   # all 3 phases, no SAP
bom chain "C:\Users\nguyeb3\Downloads\CREATE_BOM.xlsx"             # phase 1 -> 2 -> 3 in SAP
bom chain "C:\Users\nguyeb3\Downloads\CREATE_BOM.xlsx" --slow      # same, waiting after every SAP action
bom chain "C:\Users\nguyeb3\Downloads\CREATE_BOM.xlsx" --from 2    # start at phase 2 (or 3)
```

Each phase only takes what the earlier one finished. A row that is `SUCCESS` is never done again,
so a rerun is always safe; `FAILED` rows don't stop the chain - fix them and run again.

## Commands

| Command | Does |
|---|---|
| `bom create FILE` | CS01: one BOM per Parent Material + Alternative BOM of the first sheet |
| `bom change FILE` | CS02: per row change component / qty / scrap, add a line, header base qty |
| `bom assign FILE` | CA02: components of the **new** alt BOMs (Sheet1 of the chain file) -> `Routing Result` |
| `bom assign FILE --materials` | CA02: every routing x every **active** alt BOM of the `Material` column (Snowflake) -> `Result` + `Preview` |
| `bom versions FILE` | MM02: one version per routing assigned in `Routing Result` -> `Prod Version Result` |
| `bom versions FILE --materials` | MM02: every active routing x active alt BOM of the `Material` column (Snowflake, MKAL pre-check) -> `Prod Version Result` |
| `bom chain FILE` | create -> assign -> versions on one workbook |
| `bom check bom-create FILE` | Snowflake: created BOMs vs SAP -> `Validation Result` |
| `bom check bom-change FILE` | Snowflake: changed lines vs SAP -> `Validation Result` |
| `bom check pv-report FILE` | Snowflake: routings + versions per material -> `<FILE>_pv_report.xlsx` |
| `bom unmerge FILE` | unmerge cells + fill down -> `<FILE>_unmerged.xlsx` |

| Option | Works with | Meaning |
|---|---|---|
| `--dry-run` (`--check`) | create, change, assign, versions, chain | read + check + plan, write the result columns / sheets, **no SAP** |
| `--slow` | create, change, assign, versions, chain | wait after every SAP action - use when a screen is missed |
| `--rows 5-12` | create, change | only these Excel rows |
| `--continue` | assign, versions | use the result sheet as it is: `PENDING` / `FAILED` rows, **no Snowflake** |
| `--materials` | assign, versions | work list from the `Material` column + Snowflake instead of the chain |
| `--from 2` | chain | start at phase 2 (or 3) |

**assign / versions without `--continue`** rebuild the work list; `SUCCESS` rows of the old result
sheet are kept (never done twice). **With `--continue`** the result sheet is used as it is.

Rule of thumb: `--dry-run` first, look at the sheets, then the real run. Add `--slow` to watch the
first rows, stop with Ctrl+C, then run again without it.

## Snowflake lag: two ways to assign components

**Snowflake lags SAP by about 20 minutes.** A BOM created minutes ago is not in MLX_DATALAKE yet.

| | `assign FILE` (the chain) | `assign FILE --materials` |
|---|---|---|
| Use when | BOMs were just created in phase 1 | checking / completing **existing** BOMs |
| Alt BOMs | only the new one, from `Sheet1` (`Created Alt BOM`) | all active ones, from Snowflake |
| Allocation check | no (not in Snowflake yet) | yes: already assigned -> `SKIPPED` |

Don't use `--materials` on BOMs created less than ~20 min ago - the new alt BOM would be missing from
the work list with no error. Rules (0030 / 0020): [`docs/routing.md`](docs/routing.md).

## Change file (`bom change`)

`Component before` and `Item` blank = **add** the line; otherwise only the fields whose "after" value
differs are typed, after checking `Component before` (and scrap / base qty before) against SAP. Base
qty changes when `Base Qty before` and `Base Qty after` are both filled and differ. Details:
[`docs/change_bom_rate.md`](docs/change_bom_rate.md).

## Status values

| STATUS | Meaning | Processed by |
|---|---|---|
| `PENDING` | to do (written by `--dry-run`) | next run |
| `SUCCESS` | done and saved | never again |
| `SKIPPED` | not done on purpose; reason in MESSAGE | never again (clear STATUS to redo) |
| `FAILED` | error; text in MESSAGE. SAP was left **without saving** | next run |

Results are saved after every BOM / row / entry. Saving writes a temp copy and replaces the file, so
a crash cannot leave the workbook half-written. If SAP can't be brought back to a clean screen after
an error, the run stops (nothing is typed into the wrong screen).

## Code layout

| Where | What |
|---|---|
| `src/bom/` | everything above - package with tests (`pytest`), same layers as the ROUTING repo |
| `src/bom/core/` | config (plant, BOM usage, connection names; override with a local `.env`), cleaning, Snowflake, Excel |
| `src/bom/model/` | request files (create / change) and routing / version entries |
| `src/bom/sap/` | SAP session, element ids, table paging, one module per transaction: `cs01`, `cs02`, `ca02`, `mm02` |
| `src/bom/steps/` | the business rules: `CreateBom`, `ChangeBom`, `AssignComponents`, `CreateProductionVersion` |
| `src/bom/pipelines/` | request runner, result-sheet tasks, work lists, chain, workbook I/O |
| `src/bom/data/`, `checks/` | Snowflake queries and the read-only checks |
| `tools/workcenter_efficiency.py` | standalone, not BOM work: work center efficiency (ME) / utilization (MU) in CR02: `python tools/workcenter_efficiency.py FILE [slow]` |

## Documentation

| Doc | Content |
|---|---|
| [`docs/workflow.md`](docs/workflow.md) | the chain in full: phases, columns, Snowflake lag, status values |
| [`docs/routing.md`](docs/routing.md) | CA02 component assignment: rules, screens, both work lists |
| [`docs/change_bom_rate.md`](docs/change_bom_rate.md) | CS02 change algorithm and row matching |
| [`docs/TODO_bug.md`](docs/TODO_bug.md) | known bugs, open decisions, plans |
| [`docs/TODO.md`](docs/TODO.md) | open points: first live runs, CS02 search idea, CS01 scrap |
| [`docs/request_form.md`](docs/request_form.md) | what requesters fill in: create file, change file, material list |
| [`docs/history.md`](docs/history.md) | what was removed / moved and where it is now |
