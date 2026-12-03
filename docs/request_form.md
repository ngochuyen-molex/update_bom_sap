# Request forms - what requesters fill in

Two Excel files, one per kind of request. The command decides what is done, so a create row can
never run as a change. Rules below are the ones the code checks before SAP is touched
(`src/change_bom/model/requests.py`); a row that breaks one gets `STATUS = FAILED` with the reason
and is not sent to SAP.

General rules for both files:
- **First sheet**, header in row 1, one row per BOM line. Don't rename the column headers.
- Plant **1901**, BOM usage **1** (fixed; another plant / usage needs a config change).
- Materials as numbers or text (leading zeros are fine), **no formulas**.
- **No merged cells** - or run `change-bom unmerge FILE` first (fills Parent Material, Alternative
  BOM and Base Qty down).
- Leave the result columns (`STATUS`, `MESSAGE`, `Updated At`, `Created Alt BOM`) empty; the run
  fills them. A row that is `SUCCESS` or `SKIPPED` is never run again (clear STATUS to redo it).
- An `Action` column is optional. If filled it must match the file (`Create` / `Change`), else the
  row fails.

## 1. Create file - new BOM (`change-bom create FILE`, CS01)

One row per **component**; rows with the same Parent Material + Alternative BOM are one BOM.

| Column | Required | Notes |
|---|---|---|
| Parent Material | yes | on every row |
| Alternative BOM | yes | on every row; SAP assigns the real number (written to `Created Alt BOM`) |
| Component after | yes | rows without it are not BOM lines (ignored) |
| BOM rate after | yes | quantity; `921-` or `-921` for a negative quantity |
| Unit after | yes | e.g. `G`, `PC` |
| Component Scrap after | no | blank = 0. **Not typed in CS01 today** (same as before) |
| Base Qty | yes | BOM header base quantity; the **same value** on every row of the BOM (or only on the first) |

A BOM fails as a whole when: base quantity is blank, rows have different base quantities, or a
component appears twice. A single bad row (blank unit / quantity, not a number) fails only that row.

After the BOM is created, `change-bom assign FILE` and `change-bom versions FILE` (or
`change-bom chain FILE`) assign its components to the routings and create the production versions.

## 2. Change file - existing BOM (`change-bom change FILE`, CS02)

One row per **BOM line** to change or add. Only what differs between "before" and "after" is typed.

| Column | Add a line | Change a line | Base qty only | Notes |
|---|---|---|---|---|
| Parent Material | required | required | required | |
| Alternative BOM | required | required | required | |
| Item | blank | recommended | blank | finds the line; needed when the component is on 2 lines |
| Component before | blank | **required** | blank | checked against SAP before anything is typed |
| BOM rate before | - | recommended | - | shown in the message (not checked against SAP) |
| Component Scrap before | - | required if scrap changes | - | checked against SAP |
| Component after | required | optional | blank | blank = keep the component |
| BOM rate after | required | optional | - | blank = keep the quantity |
| Unit after | required | - | - | |
| Component Scrap after | optional | optional | - | blank = 0 |
| Base Qty before | - | optional | required | checked against SAP |
| Base Qty after | - | optional | required | base qty changes only when before and after are filled and differ; same new value for all rows of one BOM |

- **Add a line** = `Component before` and `Item` blank. If the component is already in the BOM the
  row is `SKIPPED`.
- **Nothing differs** -> `SKIPPED` ("Component, qty and scrap unchanged").
- A base qty change on several rows of one BOM is typed once (first row); the others are `SKIPPED`
  with "base qty is changed on row N".

## 3. Material list - existing BOMs (`assign --materials`, `versions --materials`, `check pv-report`)

First sheet with a column **`Material`** (other columns ignored, duplicates / blanks ignored).
Routings, alt BOMs and production versions come from Snowflake (~20 min behind SAP): don't use it
for BOMs created less than ~20 minutes ago - use the chain instead.
