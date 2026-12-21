# Registration benchmark

How often does Forge reopen a market data file after the Engine has finished writing it? The [benchmark](https://github.com/flowdrivenml/finthesis/blob/main/scripts/benchmark_registration.py) follows three real Rust jobs through the Python workflow API, SQLite publication registration and converted output indexing.

## Workload

The fixture serves three local Bybit-format archives over a test HTTP transport. BTCUSDT and BTCUSDC spot trades share the interval with BTCUSDT Level 2 updates. An explicit historical specification covers each instrument. The pipeline merges the streams chronologically and requests USDT valuations.

A 4 KiB normalization file target and row group target deliberately produce many small files. The two normalized publications contain 38 files each in the smaller case and 220 each in the larger case. Each case produces one merged timeline file. The converted output has an indexed reference and does not add a catalogue publication.

- **Fresh** starts with a new testing registry and no acquired archives.
- **Reuse** submits the same recipe again. The benchmark checks that all three computational stages reuse their retained outputs.
- **Resume** uses a separate 76-file fixture. After inserting the normalization records, the probe rolls back the transaction immediately before commit and raises cancellation. The resumed pipeline must finish without executing normalization again.

The registry checks cover file counts and links from the merged file to contributing normalized files. A count of zero in the earlier implementation means it could not identify a unique source file for each stream. The complete publication input selection was still recorded.

## What registration reads

After the change, **Forge opened zero archive and Parquet files after acquisition** in both fresh cases. The Engine returned the file inventory, identities and lineage needed for registration. No second Engine process rechecked the just-completed publication.

The intervals below start when each computational process exits and end when Forge records the stage outcome. These totals combine normalization, merge and conversion. The earlier implementation read a depth index in addition to the primary Parquet files. It also read merged and converted output from Python.

| Fresh post-execution totals | 76 before | 76 after | 440 before | 440 after |
| --- | ---: | ---: | ---: | ---: |
| Python archive opens | 3 | 0 | 3 | 0 |
| Python Parquet opens | 81 | 0 | 445 | 0 |
| Python payload bytes | 1,391,412 | 0 | 7,334,082 | 0 |
| Python payload digests | 82 | 0 | 446 | 0 |
| Rust Parquet opens | 77 | 0 | 441 | 0 |
| Rust payload bytes | 1,026,443 | 0 | 3,679,242 | 0 |
| Separate dataset verification processes | 3 | 0 | 3 | 0 |
| Merged file contribution links | 0 | 76 | 0 | 440 |

## Whole-pipeline I/O

During acquisition, Python checks compressed containers and syncs the files before publication. Rust now opens each archive for a fingerprint check as well as for decoding. The Rust counts include job preflight, physical input checks, processing, staged output and any separate verification. The figures come from one traced run per case. Read sizes can vary with partition access and execution order.

| Fresh pipeline totals | 76 before | 76 after | 440 before | 440 after |
| --- | ---: | ---: | ---: | ---: |
| Python archive opens | 19 | 10 | 19 | 10 |
| Python Parquet opens | 314 | 0 | 1,770 | 0 |
| Python payload bytes | 4,803,741 | 253,158 | 26,430,389 | 1,110,877 |
| Python payload file digests | 320 | 0 | 1,776 | 0 |
| Rust archive opens | 3 | 6 | 3 | 6 |
| Rust Parquet opens | 673 | 519 | 3,769 | 2,887 |
| Rust payload bytes | 50,454,633 | 48,725,616 | 264,839,155 | 257,193,100 |
| Rust payload file digests | 309 | 237 | 1,765 | 1,329 |
| Engine preflight processes | 6 | 3 | 6 | 3 |

The Linux trace counts successful readable opens and bytes returned by file read calls, including native libraries and worker threads. The filters include the compressed archives, temporary downloads, primary Parquet and Parquet sidecars. Metadata files, SQLite and executables are excluded. The OS may satisfy these reads from cache. Device traffic was not measured.

Digest counts cover whole payload files. The Python probe counts calls to the Engine management checksum helper and the archive fingerprint helper. The Rust probe counts end-of-file reads with the shared `checksums::hash_file` routine on the call stack. These figures exclude streaming digests computed during download, checksums over metadata and internal record checks.

## Timing and memory

Measurements compare the implementation at `bb84fa20` with Engine-supplied registration evidence on Linux x86-64, AMD Ryzen 9 9950X, Python 3.13.12, SQLite 3.51.1 and Rust 1.100.1. Both use release builds with `historical` and `monitor-tui` compiled and no active monitor. Three independent timed runs per case used logical CPUs 8–15. The tables report medians, with no syscall tracing, no cache flush and no competing registry writer. Other host activity and storage sync latency can affect the measurements.

| Fresh pipeline, ms unless marked | 76 before | 76 after | 440 before | 440 after |
| --- | ---: | ---: | ---: | ---: |
| Normalize execution | 607.4 | 533.9 | 2,405.5 | 3,100.2 |
| Merge execution | 163.4 | 151.7 | 406.3 | 422.6 |
| Convert execution | 31.2 | 57.5 | 105.0 | 140.3 |
| Engine execution total | 805.5 | 739.3 | 2,917.8 | 3,680.2 |
| Registration metadata preparation | 56.6 | 3.9 | 107.8 | 23.4 |
| SQLite writer acquisition | 0.338 | 0.141 | 0.276 | 0.240 |
| SQLite transactions including commit | 59.3 | 29.2 | 176.5 | 40.2 |
| Commit calls | 27.8 | 25.3 | 22.7 | 24.4 |
| Registration calls | 170.6 | 120.0 | 290.8 | 190.7 |
| Converted work index update | 10.4 | 10.3 | 10.4 | 10.7 |
| All post-execution work | 818.2 | 672.8 | 950.1 | 842.5 |
| Sampled Forge peak RSS, MiB | 153.7 | 88.1 | 179.5 | 114.9 |
| Pipeline wall time | 3,996.9 | 3,402.7 | 6,510.6 | 7,140.3 |

Registration took less time in both cases. End-to-end results were mixed. The 440-file run had a higher median wall time after the change, with most of the difference in normalization. Normalize execution ranged from 2.39 to 3.41 seconds before and 2.52 to 3.14 seconds after. These runs use deliberately small files and do not establish production throughput.

The timers overlap. The total pipeline duration includes recipe loading, acquisition, job preparation, execution and report persistence. Fixture setup and database migrations happen before timing. Engine execution includes process startup and excludes separate preflight and verification commands.

- **Metadata preparation** covers archive and parent association, file summaries and the earlier merged row scan. The new implementation prepares the registration plan before asking for the writer.
- **Writer acquisition** times `BEGIN IMMEDIATE`, including scheduling. The transaction interval starts when that call returns and includes the commit. The converted output uses a separate indexed work update.
- **Registration calls** measure normalization and merge inside `register_verified`. The broader post-execution interval also covers result processing, verification, other report writes and indexing.
- **Peak RSS** samples the entire Forge process roughly every 5 ms during post-execution work. It includes loaded libraries, excludes Rust child processes and can miss short peaks.

## Reuse and interruption

A retained output requires a fresh physical check. The revised path validates retained conversion output in Rust as well as both normalized publications and the merged timeline. The table counts standalone dataset or conversion verification processes separately from preparation and job validation.

| Path | Revision | Wall time, ms | Python bytes | Rust bytes | Verification processes |
| --- | --- | ---: | ---: | ---: | ---: |
| Reuse, 76 | Before | 1,843.5 | 4,803,741 | 1,975,576 | 3 |
| Reuse, 76 | After | 1,759.5 | 428,329 | 3,258,994 | 4 |
| Reuse, 440 | Before | 2,350.5 | 26,430,389 | 9,095,600 | 3 |
| Reuse, 440 | After | 2,619.7 | 2,143,767 | 16,359,959 | 4 |
| Interrupt, 76 | Before | 2,676.1 | 1,668,569 | 2,183,336 | 2 |
| Interrupt, 76 | After | 1,997.2 | 253,158 | 1,869,765 | 0 |
| Resume, 76 | Before | 2,046.9 | 4,375,412 | 48,760,039 | 3 |
| Resume, 76 | After | 1,691.7 | 0 | 48,409,662 | 2 |

The interruption leaves no committed normalized rows. Resume reuses the committed files, rebuilds registry links and runs the remaining merge and conversion. The interruption and the subsequent resume are timed independently. See [registration recovery](../maintenance/publications.md) for operational guidance.

## Reproduce the measurement

Start in a Linux [development checkout](setup.md) with the development and lab dependencies. Install the three release executables from the same revision as Forge. The benchmark creates a separate temporary project and testing registry under `.bin/registration/`. It copies the executables and installation manifest there, runs without exchange access and removes the project on exit.

```bash
for target in normalize merge convert
do
  forge/.venv/bin/ft engine build "$target"
done

export PYTHONPATH="$PWD"
forge/.venv/bin/python scripts/benchmark_registration.py --binaries .bin
forge/.venv/bin/python scripts/benchmark_registration.py --binaries .bin --count 110
forge/.venv/bin/python scripts/benchmark_registration.py --binaries .bin --recovery
```

Collect I/O separately. The second command needs `strace` with libunwind, `nm`, `readelf` and unstripped Engine symbols. It can take considerably longer than a timed run. Add `--count 110` for the larger case or `--recovery` for the interruption. Omit `--assert-boundary` for recovery and the earlier implementation.

```bash
forge/.venv/bin/python scripts/benchmark_registration.py --binaries .bin --trace --assert-boundary
forge/.venv/bin/python scripts/benchmark_registration.py --binaries .bin --trace-hashes
```

For the baseline, run the current benchmark script by absolute path from a separate checkout of `bb84fa20` with its own matching executables. Set `PYTHONPATH` to that checkout. The script prints JSON. Each case has a `stats` object. Keys beginning with `normalize.post.`, `merge.post.` and `convert.post.` cover the intervals after Engine completion. A missing counter means no matching event was recorded. Compare [tested boundaries](testing.md) and [runtime settings](performance.md) before interpreting timing differences.
