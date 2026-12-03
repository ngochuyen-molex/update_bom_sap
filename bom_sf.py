"""BOM header + items as they are in SAP now (MLX_DATALAKE, ~20 min behind SAP). Read only."""
import pandas as pd
import snowflake.connector
from config import SNOWFLAKE_CONNECTION
from routing_sf import clean_material, run_query

# One row per BOM item of every alt BOM (usage 1, plant 1901) of the materials.
# Header = latest change state (STKOZ); item = latest version of each node (STLKN), not deleted.
# MEINS / BMEIN are SAP internal units (ST = PC in the GUI), see UNIT_MAP.
SQL_BOM_ITEMS = """
    WITH headers AS (
        SELECT m.MATNR, m.STLNR, m.STLAL, s.BMENG, s.BMEIN, s.STLST
        FROM MLX_DATALAKE.MLX_SAP_ECC.MAST m
        JOIN MLX_DATALAKE.MLX_SAP_ECC.STKO s
            ON m.MANDT = s.MANDT AND s.STLTY = 'M' AND m.STLNR = s.STLNR AND m.STLAL = s.STLAL
        WHERE m.STLAN = '1' AND m.WERKS = '1901'
            AND m.DW_SOFT_DELETE_FLAG = 0 AND s.DW_SOFT_DELETE_FLAG = 0
            AND LTRIM(m.MATNR, '0') IN ({placeholders})
        QUALIFY ROW_NUMBER() OVER (PARTITION BY m.MATNR, m.STLAL ORDER BY s.STKOZ DESC) = 1
    )
    SELECT
        LTRIM(h.MATNR, '0') AS MATERIAL,
        LTRIM(h.STLAL, '0') AS ALT_BOM,
        h.BMENG AS BASE_QTY,
        TRIM(h.BMEIN) AS BASE_UNIT,
        h.STLST AS BOM_STATUS,
        p.POSNR AS ITEM,
        LTRIM(p.IDNRK, '0') AS COMPONENT,
        p.MENGE AS QUANTITY,
        TRIM(p.MEINS) AS UNIT,
        p.AUSCH AS SCRAP
    FROM headers h
    JOIN MLX_DATALAKE.MLX_SAP_ECC.STAS st
        ON st.STLTY = 'M' AND st.STLNR = h.STLNR AND st.STLAL = h.STLAL AND st.DW_SOFT_DELETE_FLAG = 0
    JOIN MLX_DATALAKE.MLX_SAP_ECC.STPO p
        ON p.STLTY = 'M' AND p.STLNR = st.STLNR AND p.STLKN = st.STLKN AND p.DW_SOFT_DELETE_FLAG = 0
    QUALIFY ROW_NUMBER() OVER (PARTITION BY h.MATNR, h.STLAL, st.STLKN ORDER BY st.STASZ DESC, p.STPOZ DESC) = 1
        AND TRIM(st.LKENZ) = '' AND TRIM(p.LKENZ) = ''
    ORDER BY MATERIAL, ALT_BOM, ITEM
"""

# SAP internal unit -> unit shown in the GUI / typed in Excel. Others are the same.
UNIT_MAP = {"ST": "PC"}


def gui_unit(unit):
    unit = str(unit or "").strip().upper()
    return UNIT_MAP.get(unit, unit)


def load_bom_items(materials):
    """DataFrame, one row per BOM item: MATERIAL, ALT_BOM, BASE_QTY, BASE_UNIT, BOM_STATUS,
    ITEM, COMPONENT, QUANTITY, UNIT, SCRAP (units already as in the GUI)."""
    materials = sorted({clean_material(m) for m in materials if clean_material(m)})
    if not materials:
        return pd.DataFrame()

    conn = snowflake.connector.connect(connection_name=SNOWFLAKE_CONNECTION)
    try:
        print("Snowflake: BOM items")
        df = run_query(conn, SQL_BOM_ITEMS, materials)
    finally:
        conn.close()
    if not df.empty:
        df["UNIT"] = df["UNIT"].map(gui_unit)
        df["BASE_UNIT"] = df["BASE_UNIT"].map(gui_unit)
    return df
