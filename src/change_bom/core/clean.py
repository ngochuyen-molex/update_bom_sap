"""Value cleaning shared by all layers. No SAP, Excel or Snowflake code here.
# from SAP_automation/change_bom/utils.py
"""
import pandas as pd


def clean_text(value):
    if pd.isna(value):
        return ""
    return str(value).strip()


def clean_component(value):
    """Material / component number: 5052760489.0, "005052760489" -> "5052760489"."""
    value = clean_text(value)
    try:
        # handles (.0, .000)
        return str(int(float(value))).lstrip("0")
    except ValueError:
        return value.lstrip("0")


def clean_item(value):
    """BOM item number: 10 / "10.0" -> "0010"; a single digit is x10 (1 -> "0010")."""
    value = clean_text(value)

    if value.endswith(".0"):
        value = value[:-2]

    if value.isdigit():
        if len(value) == 1 and value != "0":
            value = str(int(value) * 10)
        if len(value) < 4:
            value = value.zfill(4)

    return value


def clean_number(value):
    """Number from Excel or the SAP screen; None when blank. "160-" -> -160, "1,234.5" -> 1234.5."""
    if pd.isna(value):
        return None

    value = str(value).strip()

    if value == "":
        return None

    # SAP negative format
    # 160- -> -160
    if value.endswith("-"):
        value = "-" + value[:-1]

    # remove thousand separators
    value = value.replace(",", "")

    return float(value)


def numbers_equal(a, b, decimal_places=2):
    a = clean_number(a)
    b = clean_number(b)
    if a is None and b is None:
        return True

    if a is None or b is None:
        return False

    return round(a, decimal_places) == round(b, decimal_places)
