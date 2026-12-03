# Workflow - create BOM -> assign components -> production version

Three phases, **one workbook**. Phase 1 writes its result into the source sheet (new result
columns on each component row, all other columns unchanged); phases 2 and 3 each write
their own result sheet.

> **IMPORTANT: close the workbook in Excel before every run.** The scripts write their
> results into it during the run; an open file is locked by Windows and the save fails.

```
CREATE_BOM.xlsx  (config.CHAIN_FILE, re-exported by workbook.py)
├─ Sheet1               source (you) + phase 1 result columns   change-bom create
├─ Routing Result       phase 2                                 python routing_main.py
└─ Prod Version Result  phase 3                                 python production_version.py
```

| Phase | Script | Reads | SAP | Snowflake | Writes | One row per |
|---|---|---|---|---|---|---|
| 1 Create BOM | `change-bom create` | `Sheet1` | CS01 | no | result columns in `Sheet1` | component (source row) |
| 2 Assign components | `routing_main.py` | `Sheet1` (STATUS SUCCESS) | CA02 | routings + op 0030 WC | `Routing Result` | routing x new alt BOM |
| 3 Production version | `production_version.py` | `Routing Result` | MM02 | no | `Prod Version Result` | routing x new alt BOM |

`Routing Result` and `Prod Version Result` have the same rows in the same order (one per
routing x new alt BOM). `Sheet1` has one row per component, so it is usually longer than
the number of BOMs.

---

## 0. Snowflake lag - why the chain doesn't take the new BOM from Snowflake

> **MLX_DATALAKE lags behind SAP by about 20 minutes (or more).** Anything created or
> changed in SAP - a new BOM, a component allocation, a production version - is not in
> Snowflake until then.

Consequence for the chain: right after phase 1, the **new alt BOM is not in Snowflake yet**.
If phase 2 took its alt BOMs and allocation from Snowflake (like the task "altbom" does),
the new alt BOM would simply be missing from the work list and nothing would be assigned
to it - without any error.

So each piece of data is taken from where it is reliable:

| Data | Changed by this chain? | Source in the chain |
|---|---|---|
| New alt BOM (number) | yes, created in phase 1 | `Sheet1`, column `Created Alt BOM` (rows with STATUS SUCCESS) |
| Component allocation of the new alt BOM | yes, phase 2 | SAP screen (every routing is opened; only empty operations are ticked) |
| Routings (group, GrC, description, deleted flag) | no, existed before | Snowflake |
| Op 0030 work center | no | Snowflake |
| Routing list for production versions | - | `Routing Result` sheet (no Snowflake) |

### Two ways to build the routing work list (same code, different source)

The routing assignment is used for two different jobs, so `routing_main.py` has two tasks.
Both use the same SAP steps, rules and result format; only the work list differs:

| | Task "newbom" (this chain) | Task "altbom" (existing BOMs) |
|---|---|---|
| Use when | BOMs were **just created** (phase 1) | checking / completing assignment of **existing** BOMs |
| Materials | `Sheet1` rows with STATUS SUCCESS | input file, column `Material` |
| Alt BOMs | only the **new** one, `Created Alt BOM` in `Sheet1` | **all** active alt BOMs, from Snowflake |
| Allocation check before SAP | none (not in Snowflake yet) | Snowflake: fully assigned entries are skipped |
| Routings + op 0030 WC | Snowflake | Snowflake |
| Command | `python routing_main.py` | `python routing_main.py altbom` |

Rules of thumb:
- Don't run the task "altbom" on materials whose BOM was created less than ~20 min ago:
  the new alt BOM would be missing (use the chain, or wait).
- Any check / validation based on Snowflake (e.g. "is everything assigned now?") should
  run **at least ~20 min after** the SAP run.
- The routings must exist before phase 1; a routing created in SAP minutes before the
  run would also be missing from Snowflake.

---

## 1. Commands

Same options in every phase:

| Option | Phase 1 | Phase 2 | Phase 3 |
|---|---|---|---|
| *(none)* | create every BOM not SUCCESS yet | build work list, run CA02 | build work list, run MM02 |
| `check` | validate, fill result columns in `Sheet1`, no SAP | write `Routing Result`, no SAP | write `Prod Version Result`, no SAP |
| `continue` (`retry`) | - (a normal run always continues) | process `PENDING` / `FAILED` of `Routing Result`, **no Snowflake** | process `PENDING` / `FAILED` of `Prod Version Result` |
| `fresh` | - | rebuild `Routing Result` (keeps SUCCESS rows) | rebuild from `Routing Result` (keeps SUCCESS rows) |
| `slow` | wait after every SAP action | same | same |
| `test` | - | - | one hard-coded version, no Excel |

### All phases at once (`run_all.py`)

```powershell
cd C:\Users\nguyeb3\Downloads\SAP_automation\change_bom

python run_all.py check         # all phases without SAP: build + validate the work lists
python run_all.py               # phases 1, 2, 3 in SAP, one after the other
python run_all.py from=2        # start at phase 2 (or from=3), e.g. after fixing a problem
python run_all.py slow          # wait after every SAP action, passed on to every phase
```

Each phase is started as the normal script would be: phase 1 plain, phases 2 and 3 with
`fresh` (rebuild, SUCCESS rows kept). After each phase the result sheet is counted; the
chain stops when a phase ends with an error, when its result sheet is missing, or when it
has no SUCCESS rows for the next phase. `FAILED` rows do **not** stop the chain - the next
phase skips them, so fix them and run again.

### One phase at a time

```powershell
cd C:\Users\nguyeb3\Downloads\SAP_automation\change_bom

change-bom create CREATE_BOM.xlsx --dry-run   # 1. validate the source (no SAP)
change-bom create CREATE_BOM.xlsx             #    create BOMs (rerun = continue)

python routing_main.py check           # 2. routing list -> Routing Result
python routing_main.py                 #    assign (or: continue)
python routing_main.py continue        #    after a break / for FAILED rows

python production_version.py check     # 3. routing list from Routing Result
python production_version.py           #    create production versions
python production_version.py continue  #    after a break / for FAILED rows
```

A phase only works on the rows the previous phase finished. If phase 2 is continued later,
run phase 3 with `fresh` to pick up the routings that are now done (SUCCESS rows of
phase 3 are kept, nothing is created twice).

---

## 2. Phase 1 - create BOM (`change-bom create`, `src/change_bom`)

**Input `Sheet1`** (merged cells: run `change-bom unmerge FILE` first), read by
`src/change_bom/model/requests.py:create_requests`:

| Column | Required |
|---|---|
| `Parent Material`, `Alternative BOM` | yes, on every row |
| `Component after`, `BOM rate after`, `Unit after` | yes (rows without `Component after` are not BOM lines) |
| `Component Scrap after` | optional (blank = 0); **not typed in CS01** (same as before) |
| `Base Qty` (or `Base Qty after`) | yes, same value on every row of the BOM - entered as the **BOM header base quantity** |
| `Action` | optional; if filled it must say Create (a Change row fails: use `change-bom change`) |

Rows are grouped into one BOM per `Parent Material` + `Alternative BOM` and checked before SAP:
a row error (blank unit / qty, not a number) fails that row, a BOM error (blank or different
base quantities, a component twice) fails all rows of the BOM.

**SAP steps per BOM (CS01):** material / plant / usage -> item table -> items -> Enter x2 ->
**Header (`btn[6]`) -> base quantity (`tabsTS_HEAD/tabpKHPT/ssub/2/3/txt[2]`) -> Enter** -> Save.
The header IDs are the ones from CS02 and not yet confirmed by a CS01 recording; if the field is not
found the BOM is `FAILED` before Save (nothing created).

**Output: result columns in `Sheet1`**, filled on **every component row** of the BOM
(same values on all rows of one BOM). Missing columns are added at the end; existing
`STATUS` / `MESSAGE` columns are reused. All other columns and the formatting stay as
they are.

| Column | Meaning |
|---|---|
| Created Alt BOM | alt BOM number SAP assigned in CS01 (used by phase 2) |
| STATUS | `PENDING` (dry run) / `SUCCESS` / `SKIPPED` / `FAILED` (input check or SAP error, retried by the next run) |
| MESSAGE | SAP status bar text or error |
| Updated At | last change |

A BOM whose rows are SUCCESS is **never created again** (a rerun would make a duplicate
BOM). To mark a BOM that was created outside this script (e.g. by an older script), set
`STATUS = SUCCESS` and `Created Alt BOM` on its rows by hand. The run also writes a `Plan`
sheet (what will happen, before SAP) and a `Run log` sheet (one line per BOM run).

---

## 3. Phase 2 - assign components (`routing_main.py`, task "newbom")

- Materials and **new alt BOM** (`Created Alt BOM`) from `Sheet1` rows with `STATUS = SUCCESS`.
- **All routings of all groups and group counters** of the material from Snowflake,
  **including deleted ones**: deleted routings (`DELKZ = X`) and trial routings
  (description contains `TRIAL`) are written as `SKIPPED` and not opened in SAP.
- Only the **newly created alt BOM** is assigned. Its allocation is not checked in
  Snowflake: a BOM created a few minutes ago is not in MLX_DATALAKE yet (~20 min lag),
  so every routing is opened and the screen decides. The routings themselves already
  existed, so the lag does not matter for them.
- Operation per component: packaging -> 0030, lubricant on op 0030 `YMHI` / `YMHI-1` -> 0030,
  rest -> 0020 (details: [`routing.md`](routing.md) 4.4).

**Output `Routing Result`**: Material, Group, GrC, Description, Alt BOM, Alt BOM Text,
Op 0030 WC, Unassigned (Snowflake) (empty in this task), STATUS, MESSAGE, Updated At.

All other alt BOMs of a material: use the separate task `python routing_main.py altbom`
([`routing.md`](routing.md)).

---

## 4. Phase 3 - production version (`production_version.py`)

- Routing list from **`Routing Result`** - no Snowflake in this phase.

| Routing Result row | Prod Version Result |
|---|---|
| no routing | `SKIPPED` (same message) |
| `Deleted routing` | `SKIPPED - Deleted routing` |
| description contains `TRIAL` | `SKIPPED - Trial routing, no production version` |
| `SUCCESS` or nothing to assign on screen | `PENDING` -> created |
| `PENDING` / `FAILED` | `SKIPPED - Waiting for routing assignment (STATUS ...)`; picked up by `fresh` later |

- New version = highest version < 5000 + 1; text = routing description + ` B` + alt BOM;
  longer than 40 characters -> ` - <material>` removed once, still too long -> `FAILED`.
- **No duplicate check in SAP (removed 2026-11-27):** the MM02 overview list only shows Version,
  Text, Valid from, Valid to and Lock - routing group, GrC and alt BOM are only on each version's
  Details screen. Only the version numbers (column 0) are read to choose the next one. Protection
  against duplicates is the result sheet: SUCCESS rows are never created again.
- A production version that is SUCCESS is **never created again** (also not by `fresh`).
- **Check warning -> `FAILED` (2026-11-19):** if SAP's `Check` button opens a warning popup
  (group / GrC / alt BOM not accepted), the row is `FAILED`, not `SUCCESS`.
  The Save still runs, so SAP may have created the version anyway: **check in MM02 before
  `continue`** and set the row to SUCCESS by hand if it exists, otherwise `continue` creates it twice.
  Whether *every* such popup is really a problem is **not verified yet** -
  [`TODO_bug.md`](TODO_bug.md) section F4 has the symptom to watch for and how to undo it.
- `FAILED` with `Popup after Save` may already be saved in SAP: check in MM02 before `continue`.

**Output `Prod Version Result`**: Material, Group, GrC, Description, Alt BOM, Version Text,
New Version, STATUS, MESSAGE, Updated At.

### Standalone: production versions for a material list (`materials` mode)

`python production_version.py materials "<file>" [check|continue|fresh] [slow]`

- Materials from the first sheet, column `Material` (all rows, `Action` ignored).
- Routings + active alt BOMs from **Snowflake**, same rules as `pv_report.py`: every active
  routing x every active alt BOM; deleted (DELKZ) / trial routings, trial alt BOMs, material
  status E3 / deletion flag -> `SKIPPED`.
- Snowflake pre-check: already in MKAL -> `SKIPPED - Production version exists (Snowflake, 0003)`.
  Snowflake lags SAP ~20 min and there is no check in MM02, so a version created in the last
  ~20 min is not seen.
- Result sheet `Prod Version Result` in **that** file (first sheet unchanged).

---

## 5. Status values (all phases)

| STATUS | Meaning | Processed by |
|---|---|---|
| `PENDING` | to do | normal run, `continue` |
| `SUCCESS` | done and saved | never again |
| `SKIPPED` | not done on purpose; reason in MESSAGE | - (`fresh` re-evaluates "Waiting ...") |
| `FAILED` | error; text in MESSAGE | `continue` |

Every result sheet is saved during the run (phase 1 and 3 after every row, phase 2 every
5 rows) and when the run stops (Ctrl+C, crash). Saving writes a temp copy and replaces
the file, so a crash can't leave the workbook half-written.

---

## 6. Files

| File | Role |
|---|---|
| `config.py` | **all input file paths and fixed SAP values** (connection, plant, BOM usage, Snowflake connection, `SAVE_EVERY`) - change them here only |
| `workbook.py` | sheet names, shared column names, sheet order, safe write of result sheets; re-exports `CHAIN_FILE` from `config.py` |
| `run_all.py` | runs phases 1, 2, 3 one after the other on `CHAIN_FILE` |
| `src/change_bom/` | phase 1 (`change-bom create`) + BOM change / work center / validation; package with tests, layers like ROUTING |
| `routing_main.py`, `routing.py`, `routing_sf.py` | phase 2 (+ task altbom) |
| `production_version.py` | phase 3 |
| `models.py` | `Routing`, `ProductionVersion` |
| `connect.py` | SAP session, `slow` mode, `set_text` / `press_enter` |
| `utils.py` | `clean_component` (the one material / alt BOM cleaner) + `clean_text` |

Full inventory (incl. standalone tools and importance): [`archive/README.md`](../archive/README.md).
Start here if you are new: [`../README.md`](../README.md).
Known bugs, open decisions and plans: [`TODO_bug.md`](TODO_bug.md). CS02 search ideas: [`TODO.md`](TODO.md).

> `note.md`, cited by older notes as the background for the CS02 table scrolling, is **not in
> the repo** (checked 2026-11-17). Its sections 1-3 match `change_bom_rate.md` sections 1-3
> one for one, so all references now point there instead.
