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
├─ Sheet1               source (you) + phase 1 result columns   bom_create_main.py
├─ Routing Result       phase 2                                  routing_main.py
└─ Prod Version Result  phase 3                                  production_version.py
```

| Phase | Script | SAP | Snowflake | Writes |
|---|---|---|---|---|
| 1 Create BOM | `bom_create_main.py` | CS01 | no | result columns in `Sheet1` |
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
python bom_create_main.py check     # validate Sheet1, write PENDING / SKIPPED / FAILED, no SAP
python bom_create_main.py           # create the PENDING BOMs
python bom_create_main.py slow      # same, slowly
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

### F. Standalone tools (input file in `config.py`)

```powershell
python unmerge_excel.py                 # UNMERGE_FILE: unmerge cells + fill down (prepare a source file)
python bom_update_main.py               # CHANGE_BOM_FILE: change component / quantity / scrap, or add a line, in CS02
python bom_update_main.py slow          #    same, slowly (use for the first run)
python update_baseqty.py                # BASE_QTY_FILE: change header base quantity in CS02
python update_workcenter_efficiency.py  # WORKCENTER_FILE: work center efficiency / utilization in CR02
```
These take no options (no `check` / `continue`), except `slow` for `bom_update_main.py`.
`bom_update_main.py`: `Component before` blank = **add** the line; otherwise only the changed fields
(component / qty / scrap) are typed. Details: [`docs/change_bom_rate.md`](docs/change_bom_rate.md).

### G. Validate created / changed BOMs (read only, Snowflake)

```powershell
python bom_validate.py create            # CHAIN_FILE: full BOM vs SAP (components, qty, unit, scrap, base qty)
python bom_validate.py change            # CHANGE_BOM_FILE: only the requested lines vs SAP
python bom_validate.py change "C:\Users\nguyeb3\Downloads\CHANGE_BOM.xlsx"
```
Checks `SUCCESS` rows only, writes sheet `Validation Result` (CHECK = OK / MISMATCH / MISSING / EXTRA /
NOT YET VISIBLE). Run it ~20 min after the SAP run (Snowflake lag).

## Options

| Option | Works with | Meaning |
|---|---|---|
| *(none)* | all | do the work in SAP |
| `check` | run_all, all 3 phases, altbom, materials | build / validate and write the result sheet, **no SAP** |
| `continue` (`retry`) | phase 2, phase 3, altbom, materials | process `PENDING` / `FAILED` rows of the result sheet (phase 2 / altbom: no Snowflake) |
| `fresh` | phase 2, phase 3, altbom, materials | rebuild the work list although a result sheet exists (`SUCCESS` rows are kept) |
| `slow` | run_all, all 3 phases, altbom, materials, tests, `bom_update_main.py` | wait after every SAP action - use when a screen is missed |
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

## Standalone tools (not part of the chain)

| Script | Does | Input (in `config.py`) |
|---|---|---|
| `bom_update_main.py` | change component / quantity / scrap, or add a line, in CS02 | `CHANGE_BOM_FILE` |
| `update_baseqty.py` | change the header base quantity in CS02 | `BASE_QTY_FILE` |
| `update_workcenter_efficiency.py` | work center efficiency / utilization in CR02 | `WORKCENTER_FILE` |
| `unmerge_excel.py` | unmerge cells and fill a source file down | `UNMERGE_FILE` |

> `bom_update_main.py` and `update_workcenter_efficiency.py` save their input file with
> **one sheet only**. Never point them at the chain workbook - it would wipe
> `Routing Result` and `Prod Version Result`.

## Configuration

All paths and fixed SAP values are in [`config.py`](config.py) - change them there and
nowhere else: the input files, `SAP_CONNECTION_NAME` (`M04 [SSO]`), `PLANT` (`1901`),
`BOM_USAGE`, the Snowflake connection name from `connections.toml`, and `SAVE_EVERY`.

Needs: SAP Logon with **SAP GUI scripting enabled**, `pywin32`, `pandas`, `openpyxl`,
`snowflake-connector-python`.

## Documentation

| Doc | Content |
|---|---|
| [`docs/workflow.md`](docs/workflow.md) | the chain in full: phases, columns, Snowflake lag, status values |
| [`docs/routing.md`](docs/routing.md) | CA02 component assignment: rules, screens, both tasks |
| [`docs/change_bom_rate.md`](docs/change_bom_rate.md) | CS02 change algorithm and row matching |
| [`docs/TODO_bug.md`](docs/TODO_bug.md) | known bugs, open decisions, plans |
| [`docs/TODO.md`](docs/TODO.md) | CS02 search ideas and refactor notes |
| [`archive/README.md`](archive/README.md) | file inventory of the whole project + what was archived |
