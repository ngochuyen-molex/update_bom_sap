# TODO

## TODO-1: Search the first screen first, scroll only if not found

**Status:** Not started (idea / intention)
**Files:** `src/change_bom/sap/screens/cs02.py` -> `find_item_row()`, `find_component_row()`; paging in `src/change_bom/sap/table.py` (`rows`, `scroll`, `show`) - was `bom.py` until 2026-12-03
**Background:** see `change_bom_rate.md`, sections 1-3. (Older notes and code comments cited
a `note.md` for this; that file is **not in the repo** (checked 2026-11-17), but
`change_bom_rate.md` sections 1, 2 and 3 cover exactly the same three topics in the same
order - item vs component search, scrolling / invalid references, absolute vs visible row -
so the old section numbers still apply.)

### Goal
Search the rows already visible on screen first, without scrolling, like the
original code did. Only if the Item / Component is not found there,
scroll page by page using `scroll_bom_table()` (the current behaviour).

Expected benefits:
- Fewer scroll actions, so it is faster and there are fewer chances for SAP GUI errors.
- The original simple logic is used for small BOMs, which are most of them.

### Current behaviour
Both functions always start by scrolling to position 0 and then go page by page.
`find_component_row()` always scans every page, because it must check for
duplicates.

### Original code (for reference)
```python
def find_item_row(session, target_item):
    table = get_bom_item_table(session)
    target_item = clean_item(target_item)

    for row_idx in range(table.RowCount):
        current_item = get_item(session, row_idx)
        if current_item == target_item:
            return row_idx

    raise ValueError(f"Item {target_item} not found in BOM table.")
```

### Things to watch out for (why it is not done yet)
1. **`RowCount` vs `VisibleRowCount`:** the original loop goes up to `RowCount`
   (all rows in the BOM), but SAP cell IDs like `txt[0,row_idx]` only exist for
   rows on screen (0 .. `VisibleRowCount - 1`). With a long BOM, the original
   code would fail or read the wrong rows. The first-screen pass must loop only
   to `VisibleRowCount`.
2. **The table may already be scrolled:** after an earlier action the table might
   not be at the top. Make sure the "first screen" really starts at row 0
   (check `VerticalScrollbar.Position == 0`), or accept that whatever is on
   screen is searched first.
3. **Duplicate check for components:** finding the component on the first screen
   does not prove it is unique. The rows below could contain it again.
   Options:
   - a) Return the first match on screen (faster, but it could pick the wrong
     line if there is a duplicate further down).
   - b) If the whole BOM fits on one screen (`RowCount <= VisibleRowCount`),
     no scrolling is needed and the duplicate check is complete. Only scroll
     when the BOM is longer than one screen.  <- recommended
4. **Never reuse old table/scrollbar references after scrolling.** Always use
   `scroll_bom_table()` (see `change_bom_rate.md`, section 2).
5. The function must still return a **visible** row index (see `change_bom_rate.md`,
   section 3).

### Suggested design
```text
find_row(target):
    table = get_bom_item_table(session)

    # Pass 1: no scrolling, current screen only
    FOR i in 0 .. VisibleRowCount - 1:
        IF row i matches target: remember it

    IF item search AND found:                  return i
    IF component search AND found
       AND whole BOM fits on one screen:       check duplicates, return i

    # Pass 2: fall back to the existing page-by-page scroll search
    return existing scrolling logic (scroll_bom_table)
```

### Test after implementing
- A BOM where the target is on the first screen (should not scroll).
- A BOM where the target is further down (must scroll and still find it).
- A component that appears twice (must still fail with "matches multiple BOM rows").
- Run on demo data first and back up the Excel file.

### Prompt to reuse with an AI tool
> In `change_bom/src/change_bom/sap/screens/cs02.py` (+ `sap/table.py`), implement TODO-1 from `change_bom/docs/TODO.md`:
> change `find_item_row()` and `find_component_row()` to search the rows on the
> current screen first without scrolling, and only fall back to the existing
> scroll search (`scroll_bom_table()`) if not found. Follow the
> "Things to watch out for" and "Suggested design" sections, keep returning a
> visible row index, and read `change_bom/docs/change_bom_rate.md` sections 1-2 for
> background (`note.md` is referenced in older notes but is not in the repo).


## TODO-2: Open points after the move to `src/change_bom` (2026-12-03)

- **First live runs on demo data, with `--slow`** - the new code is tested against a fake SAP only:
  - `change-bom create` / `change`: never-recorded screens: item detail by double-click, F3 back,
    CS01 header base qty field (each is checked; a wrong one fails the row before Save).
  - `change-bom assign`: group popup, header overview, BOM popup, ticking rows + btn[5].
  - `change-bom versions`: MM02 "New details" (first run: the 2 PENDING versions of 5013310308).
- **CS01 does not type component scrap** (`Component Scrap after` of the create file is ignored, as
  before). Decide whether new BOMs should get scrap (item detail after the items, like CS02 does).
- **Component allocation table: only visible rows** are handled (no scrolling), as before.
- **No duplicate check for production versions in SAP** (TODO_bug.md F1): SUCCESS rows are never
  redone, but a version created by hand in SAP is not seen.

## Done

TODO-3 (one BOM entry point + request form) and TODO-4 (folder layout per SAP object) are done:
see [`history.md`](history.md) for what moved where, and [`request_form.md`](request_form.md) for the
request form.
