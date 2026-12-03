import os
from pathlib import Path

from dotenv import load_dotenv

# repo root = src/change_bom/core/config.py -> up 3
PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / ".env")

PLANT = os.getenv("CHANGE_BOM_PLANT", "1901")
BOM_USAGE = os.getenv("CHANGE_BOM_USAGE", "1")
SNOWFLAKE_CONNECTION = os.getenv("SNOWFLAKE_CONNECTION", "default")
SAP_CONNECTION_NAME = os.getenv("SAP_CONNECTION_NAME", "M04 [SSO]")     # entry name in SAP Logon

# Default input files (the CLI takes / asks for a file; these are used when none is given)
CHAIN_FILE = os.getenv("CHAIN_FILE", r"C:\Users\nguyeb3\Downloads\CREATE_BOM.xlsx")
CHANGE_BOM_FILE = os.getenv("CHANGE_BOM_FILE", r"C:\Users\nguyeb3\Downloads\CHANGE_BOM_list.xlsx")
WORKCENTER_FILE = os.getenv("WORKCENTER_FILE", r"C:\Users\nguyeb3\Downloads\Set MU APS.xlsx")

# Max values per IN (...) list in one query
BATCH_SIZE = 500

# MLX_DATALAKE is behind SAP by about this much: validate after it
SNOWFLAKE_LAG_MINUTES = 20
