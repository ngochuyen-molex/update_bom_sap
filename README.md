# change_bom - SAP BOM / routing / production version automation

Python SAP GUI scripting (`win32com`) for plant **1901**: create BOMs (CS01), assign BOM
components to routing operations (CA02) and create production versions (MM02), driven by
one Excel workbook. Some data (routings, work centers, current allocation) is read from
Snowflake (`MLX_DATALAKE.MLX_SAP_ECC`); everything written goes through the SAP GUI.

> **Close the workbook in Excel before every run.** The scripts write their results into it
> while they run; an open file is locked by Windows and the save fails. If that happens the
> SAP changes are already made - close the file and run `continue`.

## The chain

Three phases, **one workbook** (`config.CHAIN_FILE`, today `CREATE_BOM.xlsx`):

```
CREATE_BOM.xlsx
├─ Sheet1               source (you) + phase 1 result columns   change-bom create
├─ Routing Result       phase 2                                  routing_main.py
└─ Prod Version Result  phase 3                                  production_version.py
```

| Phase | Script | SAP | Snowflake | Writes |
|---|---|---|---|---|
| 1 Create BOM | `change-bom create` (`src/change_bom`) | CS01 | no | result columns in `Sheet1` |
| 2 Assign components | `routing_main.py` | CA02 | routings + op 0030 WC | `Routing Result` |
| 3 Production version | `production_version.py` | MM02 | no | `Prod Version Result` |

Each phase only works on the rows the previous phase finished. A row that is `SUCCESS` is
never processed again, so a rerun is always safe.

## How to run

### Before every run
1. Open a terminal in VS Code (**Terminal -> New Terminal**) and go to the project folder:
   ```powershell
   cd C:\Users\nguyeb3\Downloads\SAP_automation\change_bom
   ```
2. **Close the Excel file** the script writes to (if it's open, the script asks `[s]` save + close it /
   `[r]` retry / `[q]` stop).
3. SAP Logon with M04: the script uses the open session or opens one. Snowflake may open a browser
   window for the Koch ID login - that's normal.
4. Rule of thumb: **`check` first** (no SAP), look at the result sheet, then the real run. Add `slow` to
   watch the first rows, stop with Ctrl+C, then `continue` without `slow`.
5. BOM commands (`change-bom ...`): either install once with `pip install -e .[sap,dev]`, or use
   `python -m change_bom.cli ...` after `$env:PYTHONPATH = 'src'` in the terminal. `run_all.py` needs neither.

Options can be combined in any order, e.g. `python routing_main.py continue slow`.
Paths with spaces need quotes: `"C:\...\add_routing_test - Copy.xlsx"`.

### A. Full chain - all three phases (file: `config.CHAIN_FILE`, today `CREATE_BOM.xlsx`)

```powershell
python run_all.py check          # all 3 phases without SAP: build + validate every work list
python run_all.py                # phase 1 -> 2 -> 3 in SAP, one after the other
python run_all.py slow           # same, waiting after every SAP action
python run_all.py from=2         # start at phase 2 (skip phase 1), e.g. after fixing a problem
python run_all.py from=3         # only phase 3
python run_all.py from=2 check   # phases 2 + 3 without SAP
```
`run_all.py` starts phase 2 and 3 with `fresh` (rebuild, SUCCESS rows kept) and stops when a phase has
no SUCCESS rows for the next one. FAILED rows don't stop it - fix them and rerun.

### B. One phase only

**Phase 1 - create BOM (CS01)**, reads `Sheet1`, writes result columns into `Sheet1`:
```powershell
change-bom create "C:\Users\nguyeb3\Downloads\CREATE_BOM.xlsx" --dry-run   # check + Plan sheet, no SAP
change-bom create "C:\Users\nguyeb3\Downloads\CREATE_BOM.xlsx"             # create the BOMs not done yet
change-bom create "C:\Users\nguyeb3\Downloads\CREATE_BOM.xlsx" --slow      # same, slowly
```
A rerun always continues: SUCCESS BOMs are never created again (no `continue` / `fresh` needed).

**Phase 2 - assign components (CA02)**, reads `Sheet1` (SUCCESS rows) + Snowflake, writes `Routing Result`:
```powershell
python routing_main.py check        # work list -> Routing Result, no SAP
python routing_main.py              # first run: work list + assign in SAP
python routing_main.py continue     # carry on with Routing Result (PENDING + FAILED), no Snowflake
python routing_main.py fresh        # rebuild Routing Result from Sheet1 (SUCCESS rows kept)
python routing_main.py fresh check  # rebuild, no SAP
```

**Phase 3 - production version (MM02)**, reads `Routing Result`, writes `Prod Version Result`:
```powershell
python production_version.py check      # work list -> Prod Version Result, no SAP
python production_version.py            # first run: create the PENDING versions
python production_version.py continue   # carry on (PENDING + FAILED)
python production_version.py fresh      # rebuild from Routing Result (SUCCESS rows kept)
```
No duplicate check in MM02 (the version list has no routing / alt BOM columns): the new version is
the highest number + 1. SUCCESS rows are never created again, so reruns don't duplicate.

If a result sheet already exists, a normal run stops and tells you to use `continue` or `fresh`
(so earlier progress is never overwritten by accident).

### C. Component assignment for existing BOMs (`altbom` task, file `config.ALTBOM_FILE`)

All active alt BOMs from Snowflake, writes `Result` + `Preview` into that file:
```powershell
python routing_main.py altbom check      # work list -> Result + Preview, no SAP
python routing_main.py altbom            # first run: work list + assign in SAP
python routing_main.py altbom continue   # carry on with Result, no Snowflake
python routing_main.py altbom fresh      # rebuild (SUCCESS rows kept)
```
Don't use it for BOMs created less than ~20 min ago (Snowflake lag) - use phase 2 instead.

### D. Production versions for any material list (standalone, no chain)

Any file whose **first sheet has a `Material` column** (e.g. `add_routing_test.xlsx`). Every active
routing x every active alt BOM from Snowflake; result sheet `Prod Version Result` in that file.
```powershell
python pv_report.py "C:\Users\nguyeb3\Downloads\add_routing_test.xlsx"
#   read-only preview -> add_routing_test_pv_report.xlsx (Plan / Routings / Prod Versions / Materials)

python production_version.py materials "C:\Users\nguyeb3\Downloads\add_routing_test.xlsx" check
python production_version.py materials "C:\Users\nguyeb3\Downloads\add_routing_test.xlsx" slow
python production_version.py materials "C:\Users\nguyeb3\Downloads\add_routing_test.xlsx" continue
python production_version.py materials "C:\Users\nguyeb3\Downloads\add_routing_test.xlsx" fresh
```
Duplicates are skipped from Snowflake (MKAL) when the list is built (`exists (Snowflake, 0003)`);
versions created in SAP in the last ~20 min are not seen. Duplicate materials in the file are
read once. Running `pv_report.py` again **overwrites** the `_pv_report.xlsx` file.

### E. Single tests (one hard-coded item, no Excel)

```powershell
python routing.py slow                  # one routing x alt BOM in CA02 (values in routing.py)
python production_version.py test slow  # one production version in MM02 (values in production_version.py)
```

### F. BOM change, unmerge (`change-bom`, not part of the chain)

```powershell
change-bom change FILE --dry-run        # change file: check + Plan sheet, no SAP
change-bom change FILE --slow           # CS02: component / qty / scrap, add a line, header base qty
change-bom change FILE --rows 5-12      # only these Excel rows
change-bom unmerge FILE                 # unmerge cells + fill down -> FILE_unmerged.xlsx
change-bom --help                       # all commands and options
```
Change file: `Component before` and `Item` blank = **add** the line; otherwise only the fields whose
"after" value differs are typed, after checking `Component before` (and scrap / base qty before)
against SAP. Base qty changes when `Base Qty before` and `Base Qty after` are both filled and differ.
SUCCESS / SKIPPED rows are never run again; clear STATUS to redo a row.
Details: [`docs/change_bom_rate.md`](docs/change_bom_rate.md).

### G. Validate created / changed BOMs (read only, Snowflake)

```powershell
change-bom check bom-create "C:\Users\nguyeb3\Downloads\CREATE_BOM.xlsx"   # full BOM vs SAP
change-bom check bom-change "C:\Users\nguyeb3\Downloads\CHANGE_BOM.xlsx"   # only the requested lines
```
Checks `SUCCESS` rows only, writes sheet `Validation Result` (CHECK = OK / MISMATCH / MISSING / EXTRA /
NOT YET VISIBLE). Run it ~20 min after the SAP run (Snowflake lag).

## Options

| Option | Works with | Meaning |
|---|---|---|
| *(none)* | all | do the work in SAP |
| `check` (`--dry-run` for `change-bom`) | run_all, all 3 phases, altbom, materials, `change-bom` | build / validate and write the result sheet, **no SAP** |
| `continue` (`retry`) | phase 2, phase 3, altbom, materials | process `PENDING` / `FAILED` rows of the result sheet (phase 2 / altbom: no Snowflake) |
| `fresh` | phase 2, phase 3, altbom, materials | rebuild the work list although a result sheet exists (`SUCCESS` rows are kept) |
| `slow` (`--slow`) | run_all, all 3 phases, altbom, materials, tests, `change-bom` | wait after every SAP action - use when a screen is missed |
| `--rows 5-12` | `change-bom` | only these Excel rows |
| `from=2` \| `from=3` | `run_all.py` | start at that phase |
| `altbom` | `routing_main.py` | the second routing task (section C) |
| `materials "<file>"` | `production_version.py` | production versions for a material list (section D) |
| `test` | `production_version.py` | one hard-coded version, no Excel |

The full matrix per phase is in [`docs/workflow.md`](docs/workflow.md) section 1.

## Status values

| STATUS | Meaning | Processed by |
|---|---|---|
| `PENDING` | to do | normal run, `continue` |
| `SUCCESS` | done and saved | never again |
| `SKIPPED` | not done on purpose; reason in MESSAGE | - |
| `FAILED` | error; text in MESSAGE | `continue` |

Result sheets are saved during the run and when it stops (Ctrl+C, crash). Saving writes a
temp copy and replaces the file, so a crash cannot leave the workbook half-written.

## Two routing tasks

`routing_main.py` has the same SAP logic for two different work lists, because
**Snowflake lags SAP by about 20 minutes**:

| | `newbom` (default, the chain) | `altbom` |
|---|---|---|
| Use when | BOMs were just created in phase 1 | checking / completing **existing** BOMs |
| Alt BOMs | only the new one, from `Sheet1` | all active ones, from Snowflake |
| Command | `python routing_main.py` | `python routing_main.py altbom` |

Don't run `altbom` on BOMs created less than ~20 min ago - the new alt BOM would be missing
from the work list with no error. Details: [`docs/workflow.md`](docs/workflow.md) section 0.

## Code layout

| Where | What |
|---|---|
| `src/change_bom/` | BOM work (CS01 / CS02) and BOM validation - package with tests (`pytest`), same layers as the ROUTING repo: `core/`, `model/`, `sap/`, `steps/`, `pipelines/`, `data/`, `checks/`, `cli.py` |
| root `*.py` | routing (CA02) + production version (MM02) scripts and `run_all.py`; frozen, ROUTING takes them over |
| `update_workcenter_efficiency.py` | standalone, not BOM work: work center efficiency (ME) / utilization (MU) in CR02, input `WORKCENTER_FILE` in `config.py`: `python update_workcenter_efficiency.py` |

`change-bom` edits the file in place (other sheets kept) and adds a `Plan` and a `Run log` sheet.

## Configuration

Routing / production version scripts: [`config.py`](config.py) (`CHAIN_FILE`, `ALTBOM_FILE`,
`SAP_CONNECTION_NAME`, `PLANT`, `BOM_USAGE`, Snowflake connection, `SAVE_EVERY`).
`change-bom`: [`src/change_bom/core/config.py`](src/change_bom/core/config.py), overridable in a `.env`
file (copy [`.env.example`](.env.example)).

Needs: SAP Logon with **SAP GUI scripting enabled**; Python packages in [`requirements.txt`](requirements.txt).

## Documentation

| Doc | Content |
|---|---|
| [`docs/workflow.md`](docs/workflow.md) | the chain in full: phases, columns, Snowflake lag, status values |
| [`docs/routing.md`](docs/routing.md) | CA02 component assignment: rules, screens, both tasks |
| [`docs/change_bom_rate.md`](docs/change_bom_rate.md) | CS02 change algorithm and row matching |
| [`docs/TODO_bug.md`](docs/TODO_bug.md) | known bugs, open decisions, plans |
| [`docs/TODO.md`](docs/TODO.md) | CS02 search ideas and refactor notes |
| [`archive/README.md`](archive/README.md) | file inventory of the whole project + what was archived |
