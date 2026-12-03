# History - what was removed or moved, and where it is now

Everything listed here is still in git history: `git log --oneline -- <file>` finds the last commit
that had a file, `git show <commit>:<file>` prints it.

## 2026-12-03 (2): routing + production version scripts moved into `src/change_bom`

Deleted from the repo root (still in git history, e.g. `git show 9c93ac1:routing_main.py`).
Work lists compared old vs new on real data before deleting: `CREATE_BOM.xlsx` phase 2 + 3 identical;
`md_assign_component.xlsx` (7274 entries) identical except 34 GrC 0 entries, where the old code missed
the work center / item counts (bug A5b, fixed).

| Removed | Now |
|---|---|
| `routing_main.py` (newbom / altbom) | `change-bom assign FILE` / `change-bom assign FILE --materials` (`pipelines/task.py`, `pipelines/worklists.py`) |
| `routing.py` | rules -> `steps/assign.py`; CA02 screens -> `sap/screens/ca02.py`; `find_row` -> `sap/table.py` |
| `routing_sf.py` | `data/routing.py` (plant / usage as bound parameters) |
| `production_version.py` (chain / materials) | `change-bom versions FILE` / `--materials`; rules -> `steps/production_version.py`; MM02 -> `sap/screens/mm02.py` |
| `pv_report.py` | `change-bom check pv-report FILE` (`checks/pv_report.py`) |
| `run_all.py` | `change-bom chain FILE` (`pipelines/chain.py`) |
| `workbook.py`, `models.py`, `utils.py` | `pipelines/workbook.py`, `model/routing.py`, `core/clean.py` |
| old options `check` / `continue` / `fresh` / `slow` / `from=2` | `--dry-run` / `--continue` / normal run / `--slow` / `--from 2` |
| `python routing.py` / `production_version.py test` (one hard-coded item) | not kept: covered by the tests with a fake SAP |

`config.py` and `connect.py` stayed at the root for `update_workcenter_efficiency.py` until the cleanup below.


## 2026-12-03: BOM scripts replaced by `src/change_bom`

Deleted from the repo root (still in git history, e.g. `git show e367193:bom_update_main.py`).
`update_workcenter_efficiency.py` was removed too and restored the same day: it is not BOM work (now `tools/`, see below).
The inventory below is older and still lists them.

| Removed | Now |
|---|---|
| `bom_create_main.py`, `bom_create.py`, `reader.py` | `change-bom create` (`steps/bom.py:CreateBom`, `sap/screens/cs01.py`, `model/requests.py`) |
| `bom_update_main.py`, `update_baseqty.py` | `change-bom change` (`steps/bom.py:ChangeBom`, `sap/screens/cs02.py`) |
| `bom_validate.py`, `bom_sf.py` | `change-bom check bom-create / bom-change` (`checks/bom_validate.py`, `data/bom.py`) |
| `unmerge_excel.py` | `change-bom unmerge` (`core/excel.py`) |
| `bom.py` | CS02 code -> `sap/screens/cs02.py`; `set_text` / `press_enter` -> `connect.py` |
| unused helpers in `workbook.py`, `utils.py`, `models.py`, `config.py` | removed (only the deleted scripts used them) |

## 2026-12-03: `tools/` and repo root cleanup

| Removed | Now |
|---|---|
| `update_workcenter_efficiency.py` (root) | `tools/workcenter_efficiency.py FILE` (file as argument, SAP session from `src/change_bom`) |
| `config.py`, `connect.py` (root) | `src/change_bom/core/config.py`, `src/change_bom/sap/session.py` |
| `archive/production_version_fix.py` | removed: could not start any more (TODO_bug.md A3) |
| `archive/removed_code.py` | removed: old result helpers, replaced by `pipelines/workbook.py` |
| `archive/README.md` | this file; its old file inventory described files that no longer exist |
| TODO-3 request form in `docs/TODO.md` | [`request_form.md`](request_form.md), updated to what the code checks |

## 2026-11-16: first cleanup

`excel_utils.py` merged into `workbook.py`; `config.py` / `utils.py` added; `production_version_fix.py`
and old result helpers moved to `archive/` (now removed, see above).
