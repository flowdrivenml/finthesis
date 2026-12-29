"""Run one .sql file with DuckDB. Needs only Python and ``pip install duckdb``.

The data are tables with short names, listed in the run file. The query may read
them and nothing else, and only this script writes the result.

    python run.py query.sql        (reads data.json, or $FINTHESIS_RUN_FILE)
"""

# A script of its own that also runs outside FinThesis, so it is kept untyped.
# pyright: basic, reportPossiblyUnboundVariable=false, reportOptionalSubscript=false

import json
import os
import sys
from pathlib import Path

import duckdb

# Statements that only read data or work on tables in memory.
ALLOWED = {"SELECT", "CREATE", "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "EXPLAIN", "ANALYZE"}


def quoted(text):
    return "'" + str(text).replace("'", "''") + "'"


def name_of(text):
    return '"' + str(text).replace('"', '""') + '"'


def fail(message, line=None):
    where = f"{Path(sys.argv[1]).name}, line {line}: " if line else ""
    print(f"SQL error: {where}{message}", file=sys.stderr)
    sys.exit(1)


def main():
    query = Path(sys.argv[1])
    place = Path(os.environ.get("FINTHESIS_RUN_FILE") or "data.json")
    try:
        run = json.loads(place.read_text(encoding="utf-8"))
    except OSError:
        fail(f"There is no {place.name}. See README.md.")
    output = Path(run.get("output") or "out").resolve()
    output.mkdir(parents=True, exist_ok=True)
    text = query.read_text(encoding="utf-8")

    database = duckdb.connect()
    files = {
        name: [str(Path(f).resolve()) for f in item["files"]] for name, item in run["data"].items()
    }
    every = ", ".join(quoted(f) for found in files.values() for f in found)
    database.execute(f"SET allowed_paths=[{every}]")
    # Where DuckDB puts what does not fit in memory.
    spill = output / ".spill"
    database.execute(f"SET temp_directory={quoted(spill)}")
    folders = f"{quoted(str(output) + os.sep)}, {quoted(str(spill) + os.sep)}"
    database.execute(f"SET allowed_directories=[{folders}]")
    # Times are UTC, as they are stored: hour() must not follow this computer's zone.
    database.execute("SET TimeZone='UTC'")
    database.execute("SET enable_external_access=false")
    database.execute("SET lock_configuration=true")
    for name, found in files.items():
        reader = "read_parquet" if found[0].lower().endswith(".parquet") else "read_csv_auto"
        listed = ", ".join(quoted(f) for f in found)
        database.execute(f"CREATE VIEW {name_of(name)} AS SELECT * FROM {reader}([{listed}])")

    try:
        statements = database.extract_statements(text)
    except duckdb.Error as error:
        fail(str(error))
    result, position = False, 0
    for number, statement in enumerate(statements):
        start = text.find(statement.query, position)
        position = max(start, position) + len(statement.query)
        above = text[: max(start, 0)].count("\n")
        first = (
            above
            + statement.query[: len(statement.query) - len(statement.query.lstrip())].count("\n")
            + 1
        )
        kind = statement.type.name
        if kind not in ALLOWED:
            fail(
                f"{kind} is not allowed here. A query only reads; the last SELECT is the result.",
                first,
            )
        try:
            if kind == "SELECT" and number == len(statements) - 1:
                # A table first, so that the query itself never names a file to write.
                database.execute(
                    "CREATE TEMP TABLE finthesis_result AS " + statement.query.rstrip().rstrip(";")
                )
                result = True
            else:
                database.execute(statement.query)
        except duckdb.Error as error:
            message = str(error)
            line = first
            for row in message.splitlines():
                if row.startswith("LINE ") and row[5:].split(":")[0].isdigit():
                    line = above + int(row[5:].split(":")[0])
            fail(message, line)
    if not result:
        fail("The last statement must be a SELECT: its rows are the result.")
    target = output / "result.parquet"
    database.execute(f"COPY finthesis_result TO {quoted(target)} (FORMAT parquet)")
    rows = database.execute("SELECT count(*) FROM finthesis_result").fetchone()[0]
    print(f"{rows} rows written to result.parquet")


if __name__ == "__main__":
    main()
