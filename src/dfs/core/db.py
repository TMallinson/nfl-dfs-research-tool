"""Small DuckDB helpers shared by the writers."""

from __future__ import annotations

import duckdb
import polars as pl


def append(c: duckdb.DuckDBPyConnection, table: str, df: pl.DataFrame) -> None:
    """Append df to table by column name, creating the table if needed and adding any new columns
    (older rows keep NULL), so a writer can gain an output column without a manual migration."""
    c.register("_append", df.to_arrow())
    c.execute(f'CREATE TABLE IF NOT EXISTS "{table}" AS SELECT * FROM _append WHERE false')
    have = {r[0] for r in c.execute(f'SELECT column_name FROM (DESCRIBE "{table}")').fetchall()}
    for name, typ in c.execute("SELECT column_name, column_type FROM (DESCRIBE _append)").fetchall():
        if name not in have:
            c.execute(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {typ}')
    c.execute(f'INSERT INTO "{table}" BY NAME SELECT * FROM _append')
    c.unregister("_append")
