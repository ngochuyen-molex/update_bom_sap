"""Snowflake connection + batched queries (same as ROUTING core/db.py)."""
from contextlib import contextmanager

import pandas as pd

from change_bom.core.config import BATCH_SIZE, SNOWFLAKE_CONNECTION


def snowflake_conn():
    import snowflake.connector
    return snowflake.connector.connect(connection_name=SNOWFLAKE_CONNECTION)


@contextmanager
def snowflake_session(conn=None):
    """Use the given connection, or open one and close it afterwards."""
    if conn is not None:
        yield conn
        return
    own = snowflake_conn()
    try:
        yield own
    finally:
        own.close()


def query(conn, sql, params=None):
    """Run a Snowflake query with bound params (%s) and return a DataFrame.
    Decimals become floats, same as pd.read_sql."""
    cur = conn.cursor()
    try:
        cur.execute(sql, params or [])
        columns = [c[0] for c in cur.description]
        return pd.DataFrame.from_records(cur.fetchall(), columns=columns, coerce_float=True)
    finally:
        cur.close()


def placeholders(values):
    return ", ".join(["%s"] * len(values))


def batches(values, size=BATCH_SIZE):
    values = list(values)
    for start in range(0, len(values), size):
        yield values[start:start + size]


def query_in_batches(conn, sql_template, values, params_before=(), params_after=(), columns=(), params_for=None):
    """Run sql_template once per batch of `values` and stack the results.
    sql_template must contain {placeholders} where the IN list goes (it may appear more than once:
    then pass params_for(batch) -> the full parameter list).
    `columns` is the result shape to return when `values` is empty."""
    values = list(dict.fromkeys(values))
    build = params_for or (lambda batch: [*params_before, *batch, *params_after])
    frames = [
        query(conn, sql_template.format(placeholders=placeholders(batch)), build(batch))
        for batch in batches(values)
    ]
    if not frames:
        return pd.DataFrame(columns=list(columns))
    return pd.concat(frames, ignore_index=True)
