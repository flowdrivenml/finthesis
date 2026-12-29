# Programs in a project

A program is a folder of a research project with a `finthesis.toml`. The folder
works without FinThesis: its README says how.

## finthesis.toml

```toml
version = 1                      # required
name = "momentum-fast"           # required, at most 80 characters
language = "rust"                # "rust", "sql", "python" or "other"
about = "The same idea in Rust." # optional
build = ["cargo", "build", "--release", "--locked"]  # optional
run = ["target/release/momentum-fast"]               # required, except for SQL
# query = "query.sql"            # SQL only, instead of build and run

[data]
bars = "binance/btcusdt-perp/bars"   # short name = dataset id
```

Commands are lists of words and never go through a shell. A first word with a `/`
is inside the program's folder. Unknown keys are refused. A dataset id is its
name in `ft data list`; `raw:NAME` chooses the original files when both exist.
The newest version is read, and the run records which one.

## What a program is given

`FINTHESIS_RUN_FILE` names a JSON file:

```json
{
  "version": 1,
  "data": {"bars": {"files": ["/.../a.parquet"], "format": "parquet"}},
  "output": "/.../out"
}
```

The files are only for reading. The program writes at least one `.parquet`,
`.csv` or `.json` file in `output` and ends with 0. What it prints is its log.
A program can still do what its user can do on the computer: FinThesis gives it
no write path to data and says afterwards if a data file changed. SQL is
narrower: it can read its data and nothing else.

Variables whose names look like keys (`KEY`, `TOKEN`, `SECRET`, `PASSWORD`,
`CREDENTIAL`) are not passed on. `CARGO_TARGET_DIR` is the folder's `target/`.

## Kept runs

`<project>/.runs/<program>/<number>/` holds `record.json`, `log.txt`, `out/` and
a copy of the source. They are written once, made read-only, ignored by Git and
removed only by "Delete this run". The copy leaves out data, builds, `.env`,
links and anything that looks like a key. "Most memory used" is the largest
single process, measured with `/usr/bin/time`; without it, nothing is shown.

## Why Rust reads Parquet with `parquet` and `arrow`

Measured on 32 cores, a clean release build of a program that reads and writes
Parquet:

| Library | Packages | Build | `target/` | Program |
| --- | --- | --- | --- | --- |
| `parquet` + `arrow` 60 | 106 | 24 s | 318 MB | 13 MB |
| `polars` | 347 | 65 s | 1.2 GB | 103 MB |

Both are well kept. The smaller one is the starter; anyone who prefers Polars can
add it to `Cargo.toml`.

## Same answer?

Two results are compared row by row with DuckDB, without running anything: a kept
run's result, or a file in the project's `results/` folder. A notebook saves one with

```python
from forge.datastore import save_result

save_result(frame, "name")
```

The columns and tolerance to start from can be written in `finthesis.toml`;
Studio reads them and never writes them.

```toml
[compare]
keys = ["market", "event_time"]
tolerance = 0.000000001
```
