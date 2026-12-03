"""Value cleaning for the routing / production version scripts (BOM: src/change_bom/core/clean.py)."""
import pandas as pd


def clean_text(value):
    if pd.isna(value):
        return ""
    return str(value).strip()

def clean_component(value):
    value = clean_text(value)
    try:
        # handles (.0, .000)
        return str(int(float(value))).lstrip("0")
    except ValueError:
        return value.lstrip("0")
