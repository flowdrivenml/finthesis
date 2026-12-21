use crate::{merge_test_job::small_runtime, publication::bounded_trade_job};
use finthesis_engine::historical::merge::{execute_unified_merge_job, validate_committed_merge};

#[test]
fn executes_generated_merge_job() {
    let temporary = tempfile::tempdir().unwrap();
    let job = bounded_trade_job(temporary.path().join("merged"));
    let mut runtime = small_runtime();
    runtime.resources.memory_limit_mb = 2048;
    let job = job.with_runtime(runtime).unwrap();
    let merged = execute_unified_merge_job(&job, temporary.path()).unwrap();
    assert_eq!(merged.job_id, job.job_id);
    assert!(merged.events_written > 0);
    assert_eq!(merged.events_written, merged.trade_events);
    assert_eq!(merged.partitions_completed, 1);
    validate_committed_merge(&merged.dataset_path).unwrap();
}

#[test]
fn cli_preserves_publication_evidence() {
    use std::{fs, path::Path, process::Command};
    let project = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
    let python = std::env::var_os("FINTHESIS_FORGE_TEST_PYTHON");
    let mut modes = vec!["standalone"];
    #[cfg(feature = "monitor-tui")]
    modes.extend(["merge", "detached-committed"]);
    if python.is_some() {
        modes.extend(["forge", "forge-json", "forge-recover", "forge-prepare"]);
    }
    for mode in modes {
        let root = tempfile::tempdir().unwrap();
        let job = crate::publication::make_job(root.path(), &[111], &[105]);
        let source = root.path().join("merge-job.json");
        fs::write(&source, serde_json::to_vec(&job).unwrap()).unwrap();
        let runtime = root.path().join("merge.toml");
        fs::write(
            &runtime,
            "schema_version=1\n[resources]\nworkers=1\nmemory_limit_mb=2048\nmax_open_files=64\n[partitioning]\npartitions_per_worker=1\n[parquet]\nrow_group_target_mb=1\nfile_target_mb=4\n",
        ).unwrap();

        let binary = env!("CARGO_BIN_EXE_finthesis-merge");
        if matches!(mode, "standalone" | "merge" | "detached-committed") {
            let receipt = root.path().join("engine-result.json");
            let mut command = if mode == "standalone" {
                Command::new(binary)
            } else {
                let mut driver = Command::new("python3");
                driver
                    .arg(project.join("engine/tests/historical/support/monitor.py"))
                    .arg(mode)
                    .arg(binary);
                driver
            };
            let result = command
                .current_dir(project)
                .arg("--config")
                .arg(&runtime)
                .arg("--job")
                .arg(&source)
                .arg("--result-file")
                .arg(&receipt)
                .output()
                .unwrap();
            assert!(result.status.success(), "{result:?}");
            let envelope: serde_json::Value =
                serde_json::from_slice(&fs::read(&receipt).unwrap()).unwrap();
            assert_eq!(envelope["status"], "complete");
            assert_eq!(envelope["kind"], "merge_result");
            assert_eq!(envelope["job_id"], job.job_id);
            assert!(Path::new(envelope["manifest_path"].as_str().unwrap()).is_file());
            validate_committed_merge(Path::new(envelope["dataset_path"].as_str().unwrap()))
                .unwrap();
            continue;
        }
        let result = Command::new(python.as_deref().unwrap())
            .env("PYTHONPATH", project)
            .arg(project.join("engine/tests/historical/merge/execution/forge_cli.py"))
            .arg(mode)
            .arg(env!("CARGO_BIN_EXE_finthesis-merge"))
            .arg(&source)
            .arg(&runtime)
            .output()
            .unwrap();
        assert!(
            result.status.success(),
            "{mode}: {}{}",
            String::from_utf8_lossy(&result.stdout),
            String::from_utf8_lossy(&result.stderr)
        );
    }
}
