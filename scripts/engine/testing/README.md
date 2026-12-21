# Bounded Rust verification

Run the portable historical suite from the checkout with locked dependencies. To isolate individual cases, build once and pass Cargo's artifact list to the bounded runner. The runner skips ignored tests and gives each selected case a separate process.

```bash
cargo test --locked --manifest-path engine/Cargo.toml --features historical --tests
run_dir=$(mktemp -d)
cargo test --locked --manifest-path engine/Cargo.toml --features historical --tests --no-run \
  --message-format=json > "$run_dir/tests.jsonl" &&
  python3 scripts/engine/testing/bounded_tests.py "$run_dir/tests.jsonl" "$run_dir/results" --run
```

Use `--targets` and `--cases` with regular expressions to narrow the selection. Check the number of cases selected before treating the run as coverage.
