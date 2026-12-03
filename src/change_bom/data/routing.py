"""Routing / alt BOM / production version queries (PLKO, MAPL, PLAS, PLPO, CRHD, PLMZ, MAST, STKO,
STAS, STPO, MKAL, MARC). Read only; plant and usage are bound parameters.
# from SAP_automation/change_bom/routing_sf.py + pv_report.py
"""
from change_bom.core.clean import clean_component
from change_bom.core.config import BOM_USAGE, PLANT
from change_bom.core.db import query_in_batches

# One row per routing (material + group + group counter) at the plant.
# No PLAS/PLPO/CRHD join: those repeat each routing once per operation / work center.
SQL_ROUTINGS = """
    SELECT
        LTRIM(mp.MATNR, '0') AS MATERIAL,
        TRIM(pk.PLNNR) AS ROUTING_GROUP,
        LTRIM(pk.PLNAL, '0') AS GROUP_COUNTER,
        pk.KTEXT AS ROUTING_DESCRIPTION,
        COALESCE(TRIM(pk.DELKZ), '') AS ROUTING_DELETED
    FROM MLX_DATALAKE.MLX_SAP_ECC.MAPL mp
    JOIN MLX_DATALAKE.MLX_SAP_ECC.PLKO pk
        ON mp.MANDT = pk.MANDT
        AND mp.PLNTY = pk.PLNTY
        AND mp.PLNNR = pk.PLNNR
        AND mp.PLNAL = pk.PLNAL
    WHERE pk.WERKS = %s
        AND mp.PLNTY = 'N'          -- standard routing (CA02); Q = rate routing (CA22)
        AND TRIM(pk.LOEKZ) = ''
        AND TRIM(mp.LOEKZ) = ''
        AND pk.DW_SOFT_DELETE_FLAG = 0
        AND mp.DW_SOFT_DELETE_FLAG = 0
        AND LTRIM(mp.MATNR, '0') IN ({placeholders})
    -- PLKO can hold several change states of a routing: keep the latest one
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY mp.MATNR, pk.PLNNR, pk.PLNAL
        ORDER BY pk.ZAEHL DESC) = 1
    ORDER BY MATERIAL, ROUTING_GROUP, GROUP_COUNTER
"""

# Active alt BOMs: usage, plant, status 01 on the latest change state (STKOZ)
SQL_ALT_BOMS = """
    SELECT
        LTRIM(m.MATNR, '0') AS MATERIAL,
        LTRIM(m.STLAL, '0') AS ALT_BOM,
        COALESCE(TRIM(s.STKTX), '') AS ALT_BOM_TEXT
    FROM MLX_DATALAKE.MLX_SAP_ECC.MAST m
    JOIN MLX_DATALAKE.MLX_SAP_ECC.STKO s
        ON m.MANDT = s.MANDT AND s.STLTY = 'M' AND m.STLNR = s.STLNR AND m.STLAL = s.STLAL
    WHERE m.STLAN = %s AND m.WERKS = %s
        AND m.DW_SOFT_DELETE_FLAG = 0 AND s.DW_SOFT_DELETE_FLAG = 0
        AND LTRIM(m.MATNR, '0') IN ({placeholders})
    QUALIFY ROW_NUMBER() OVER (PARTITION BY m.MATNR, m.STLAL ORDER BY s.STKOZ DESC) = 1
        AND s.STLST = '01'
"""

# Work center of operation 0030 per routing (latest change state, not deleted)
SQL_OP_0030_WC = """
    SELECT
        LTRIM(mp.MATNR, '0') AS MATERIAL,
        TRIM(pk.PLNNR) AS ROUTING_GROUP,
        LTRIM(pk.PLNAL, '0') AS GROUP_COUNTER,
        TRIM(cr.ARBPL) AS WORK_CENTER
    FROM MLX_DATALAKE.MLX_SAP_ECC.MAPL mp
    JOIN MLX_DATALAKE.MLX_SAP_ECC.PLKO pk
        ON mp.MANDT = pk.MANDT AND mp.PLNTY = pk.PLNTY AND mp.PLNNR = pk.PLNNR AND mp.PLNAL = pk.PLNAL
    JOIN MLX_DATALAKE.MLX_SAP_ECC.PLAS ps
        ON pk.MANDT = ps.MANDT AND pk.PLNTY = ps.PLNTY AND pk.PLNNR = ps.PLNNR AND pk.PLNAL = ps.PLNAL
        AND ps.LOEKZ = ' ' AND ps.DW_SOFT_DELETE_FLAG = 0
    JOIN MLX_DATALAKE.MLX_SAP_ECC.PLPO po
        ON ps.MANDT = po.MANDT AND ps.PLNTY = po.PLNTY AND ps.PLNNR = po.PLNNR AND ps.PLNKN = po.PLNKN
        AND po.DW_SOFT_DELETE_FLAG = 0
    JOIN MLX_DATALAKE.MLX_SAP_ECC.CRHD cr
        ON po.ARBID = cr.OBJID AND po.MANDT = cr.MANDT
    WHERE pk.WERKS = %s AND mp.PLNTY = 'N'
        AND TRIM(pk.LOEKZ) = '' AND TRIM(mp.LOEKZ) = ''
        AND pk.DW_SOFT_DELETE_FLAG = 0 AND mp.DW_SOFT_DELETE_FLAG = 0
        AND po.VORNR = '0030'
        AND LTRIM(mp.MATNR, '0') IN ({placeholders})
    QUALIFY ROW_NUMBER() OVER (PARTITION BY mp.MATNR, pk.PLNNR, pk.PLNAL ORDER BY po.ZAEHL DESC) = 1
"""

# Component allocation: one row per routing x alt BOM x BOM item, OPERATION empty = not assigned.
# Parameters: plant, materials (routings) + usage, plant, materials (alt BOMs) - see allocation().
SQL_ALLOCATION = """
    WITH routings AS (
        SELECT mp.MATNR, pk.PLNNR, pk.PLNAL
        FROM MLX_DATALAKE.MLX_SAP_ECC.MAPL mp
        JOIN MLX_DATALAKE.MLX_SAP_ECC.PLKO pk
            ON mp.MANDT = pk.MANDT AND mp.PLNTY = pk.PLNTY AND mp.PLNNR = pk.PLNNR AND mp.PLNAL = pk.PLNAL
        WHERE pk.WERKS = %s AND mp.PLNTY = 'N'
            AND TRIM(pk.LOEKZ) = '' AND TRIM(mp.LOEKZ) = ''
            AND pk.DW_SOFT_DELETE_FLAG = 0 AND mp.DW_SOFT_DELETE_FLAG = 0
            AND LTRIM(mp.MATNR, '0') IN ({placeholders})
        QUALIFY ROW_NUMBER() OVER (PARTITION BY mp.MATNR, pk.PLNNR, pk.PLNAL ORDER BY pk.ZAEHL DESC) = 1
    ),
    alt_boms AS (
        SELECT m.MATNR, m.STLNR, m.STLAL
        FROM MLX_DATALAKE.MLX_SAP_ECC.MAST m
        JOIN MLX_DATALAKE.MLX_SAP_ECC.STKO s
            ON m.MANDT = s.MANDT AND s.STLTY = 'M' AND m.STLNR = s.STLNR AND m.STLAL = s.STLAL
        WHERE m.STLAN = %s AND m.WERKS = %s
            AND m.DW_SOFT_DELETE_FLAG = 0 AND s.DW_SOFT_DELETE_FLAG = 0
            AND LTRIM(m.MATNR, '0') IN ({placeholders})
        QUALIFY ROW_NUMBER() OVER (PARTITION BY m.MATNR, m.STLAL ORDER BY s.STKOZ DESC) = 1
            AND s.STLST = '01'
    ),
    items AS (
        SELECT a.MATNR, a.STLNR, a.STLAL, st.STLKN, p.POSNR, p.IDNRK
        FROM alt_boms a
        JOIN MLX_DATALAKE.MLX_SAP_ECC.STAS st
            ON st.STLTY = 'M' AND st.STLNR = a.STLNR AND st.STLAL = a.STLAL AND st.DW_SOFT_DELETE_FLAG = 0
        JOIN MLX_DATALAKE.MLX_SAP_ECC.STPO p
            ON p.STLTY = 'M' AND p.STLNR = st.STLNR AND p.STLKN = st.STLKN AND p.DW_SOFT_DELETE_FLAG = 0
        QUALIFY ROW_NUMBER() OVER (PARTITION BY a.MATNR, a.STLAL, st.STLKN ORDER BY st.STASZ DESC, p.STPOZ DESC) = 1
            AND TRIM(st.LKENZ) = '' AND TRIM(p.LKENZ) = ''
    ),
    alloc AS (
        SELECT z.PLNNR, z.PLNAL, z.STLNR, z.STLAL, z.STLKN, po.VORNR
        FROM MLX_DATALAKE.MLX_SAP_ECC.PLMZ z
        JOIN MLX_DATALAKE.MLX_SAP_ECC.PLPO po
            ON po.MANDT = z.MANDT AND po.PLNTY = z.PLNTY AND po.PLNNR = z.PLNNR AND po.PLNKN = z.PLNKN
            AND po.DW_SOFT_DELETE_FLAG = 0
        WHERE z.PLNTY = 'N' AND z.STLTY = 'M' AND z.DW_SOFT_DELETE_FLAG = 0
            AND z.PLNNR IN (SELECT PLNNR FROM routings)
        QUALIFY ROW_NUMBER() OVER (PARTITION BY z.PLNNR, z.ZUONR ORDER BY z.ZAEHL DESC, po.ZAEHL DESC) = 1
            AND TRIM(z.LOEKZ) = ''
    )
    SELECT
        LTRIM(r.MATNR, '0') AS MATERIAL,
        TRIM(r.PLNNR) AS ROUTING_GROUP,
        LTRIM(r.PLNAL, '0') AS GROUP_COUNTER,
        LTRIM(i.STLAL, '0') AS ALT_BOM,
        i.POSNR AS ITEM,
        LTRIM(i.IDNRK, '0') AS COMPONENT,
        COALESCE(mk.MAKTX, '') AS COMPONENT_DESCRIPTION,
        COALESCE(a.VORNR, '') AS OPERATION
    FROM routings r
    JOIN items i ON i.MATNR = r.MATNR
    LEFT JOIN alloc a
        ON a.PLNNR = r.PLNNR AND a.PLNAL = r.PLNAL
        AND a.STLNR = i.STLNR AND a.STLAL = i.STLAL AND a.STLKN = i.STLKN
    LEFT JOIN MLX_DATALAKE.MLX_SAP_ECC.MAKT mk
        ON mk.MATNR = i.IDNRK AND mk.SPRAS = 'E' AND mk.DW_SOFT_DELETE_FLAG = 0
"""

# Existing production versions at the plant. DW_SOFT_DELETE_FLAG = 1 = deleted in SAP.
SQL_PROD_VERSIONS = """
    SELECT
        LTRIM(MATNR, '0') AS MATERIAL,
        VERID AS VERSION,
        COALESCE(TRIM(TEXT1), '') AS VERSION_TEXT,
        TRIM(PLNTY) AS ROUTING_TYPE,
        TRIM(PLNNR) AS ROUTING_GROUP,
        LTRIM(ALNAL, '0') AS GROUP_COUNTER,
        LTRIM(STLAL, '0') AS ALT_BOM,
        TRIM(STLAN) AS BOM_USAGE,
        ADATU AS VALID_FROM,
        BDATU AS VALID_TO,
        COALESCE(TRIM(MKSP), '') AS LOCKED
    FROM MLX_DATALAKE.MLX_SAP_ECC.MKAL
    WHERE WERKS = %s
        AND DW_SOFT_DELETE_FLAG = 0
        AND LTRIM(MATNR, '0') IN ({placeholders})
    ORDER BY MATERIAL, VERSION
"""

# Material status at the plant (E3 = not active in this plant, LVORM = flagged for deletion)
SQL_MATERIAL_STATUS = """
    SELECT
        LTRIM(MATNR, '0') AS MATERIAL,
        COALESCE(TRIM(MMSTA), '') AS MATERIAL_STATUS,
        COALESCE(TRIM(LVORM), '') AS MATERIAL_DELETED
    FROM MLX_DATALAKE.MLX_SAP_ECC.MARC
    WHERE WERKS = %s
        AND DW_SOFT_DELETE_FLAG = 0
        AND LTRIM(MATNR, '0') IN ({placeholders})
"""

ROUTING_COLUMNS = ["MATERIAL", "ROUTING_GROUP", "GROUP_COUNTER", "ROUTING_DESCRIPTION", "ROUTING_DELETED"]
ALT_BOM_COLUMNS = ["MATERIAL", "ALT_BOM", "ALT_BOM_TEXT"]
WC_COLUMNS = ["MATERIAL", "ROUTING_GROUP", "GROUP_COUNTER", "WORK_CENTER"]
ALLOCATION_COLUMNS = ["MATERIAL", "ROUTING_GROUP", "GROUP_COUNTER", "ALT_BOM", "ITEM", "COMPONENT",
                      "COMPONENT_DESCRIPTION", "OPERATION"]
VERSION_COLUMNS = ["MATERIAL", "VERSION", "VERSION_TEXT", "ROUTING_TYPE", "ROUTING_GROUP", "GROUP_COUNTER",
                   "ALT_BOM", "BOM_USAGE", "VALID_FROM", "VALID_TO", "LOCKED"]
STATUS_COLUMNS = ["MATERIAL", "MATERIAL_STATUS", "MATERIAL_DELETED"]


def materials_list(materials):
    """5052760489 / "005052760489" / 5052760489.0 -> sorted unique "5052760489"."""
    return sorted({clean_component(m) for m in materials if clean_component(m)})


def _blank_to_zero(df, *columns):
    # GrC / alt BOM 0 comes back as "" after LTRIM('0'): "0", same key everywhere
    for col in columns:
        if col in df.columns:
            df[col] = df[col].fillna("").replace("", "0")
    return df


def routings(conn, materials, plant=PLANT):
    return _blank_to_zero(query_in_batches(conn, SQL_ROUTINGS, materials_list(materials), params_before=[plant],
                                           columns=ROUTING_COLUMNS), "GROUP_COUNTER")


def alt_boms(conn, materials, plant=PLANT, usage=BOM_USAGE):
    return _blank_to_zero(query_in_batches(conn, SQL_ALT_BOMS, materials_list(materials),
                                           params_before=[usage, plant], columns=ALT_BOM_COLUMNS), "ALT_BOM")


def op_0030_work_centers(conn, materials, plant=PLANT):
    return _blank_to_zero(query_in_batches(conn, SQL_OP_0030_WC, materials_list(materials), params_before=[plant],
                                           columns=WC_COLUMNS), "GROUP_COUNTER")


def allocation(conn, materials, plant=PLANT, usage=BOM_USAGE):
    return _blank_to_zero(query_in_batches(
        conn, SQL_ALLOCATION, materials_list(materials), columns=ALLOCATION_COLUMNS,
        params_for=lambda batch: [plant, *batch, usage, plant, *batch]), "GROUP_COUNTER", "ALT_BOM")


def production_versions(conn, materials, plant=PLANT):
    return _blank_to_zero(query_in_batches(conn, SQL_PROD_VERSIONS, materials_list(materials), params_before=[plant],
                                           columns=VERSION_COLUMNS), "GROUP_COUNTER", "ALT_BOM")


def material_status(conn, materials, plant=PLANT):
    return query_in_batches(conn, SQL_MATERIAL_STATUS, materials_list(materials), params_before=[plant],
                            columns=STATUS_COLUMNS)
