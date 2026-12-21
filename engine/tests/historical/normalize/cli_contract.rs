//! Real CLI processes over tiny deterministic sources, with retained artifacts.
use crate::support::{
    self,
    fixtures::{concrete_stream, workload},
    runtime::TestRun,
};
use finthesis_engine::{
    historical::{
        config::PreparedBatch,
        job::{ContentType, InstrumentKind},
        normalize::{
            ProcessingErrorCode, ProcessingResult, ProcessingStatus,
            response::{NormalizationError, NormalizationResponse},
        },
    },
    shared::domain::canonical::Exchange,
};
use serde_json::{Value, json};
use std::{fs, io::Write, path::Path, process::Command};
fn fixture(multi: bool) -> (TestRun, PreparedBatch) {
    let mut run = TestRun::new("execution/cli_contract").unwrap();
    let all = workload().unwrap();
    let pick = |kind| {
        let mut selected =
            concrete_stream(&all, Exchange::Bybit, InstrumentKind::Spot, kind, 1).unwrap();
        selected.jobs[0].tasks.truncate(1);
        selected
    };
    let mut b = pick(ContentType::Trades);
    if multi {
        b.jobs.extend(pick(ContentType::Depth).jobs);
    }
    b.jobs[0].job_id.0 = 9007199254740993;
    b.jobs[0].dataset_id.0 = 9007199254740995;
    let input = run.path.join("trade.csv.gz");
    let mut gzip = flate2::write::GzEncoder::new(
        fs::File::create(&input).unwrap(),
        flate2::Compression::default(),
    );
    gzip.write_all(b"id,timestamp,price,volume,side,rpi\n7,1250,200,3,buy,0\n")
        .unwrap();
    gzip.finish().unwrap();
    b.jobs[0].tasks[0].input_path = input;
    if multi {
        b.jobs[1].tasks[0].input_path = run.path.join("unavailable-depth.zip");
    }
    let mut config = run.runtime(Default::default()).unwrap();
    // These CLI contract sources contain only a handful of tiny records. Give
    // their explicit synthetic runtime matching safety bounds, rather than the
    // production metadata allowances that exceed its 1 GiB test reservation.
    config.resources.normalization_limits.record_bytes = 64 * 1024;
    config.resources.normalization_limits.metric_entries = 256;
    config.resources.normalization_limits.depth_levels = 4096;
    config.resources.normalization_limits.reconciliation_bytes = 8 * 1024 * 1024;
    let mut value: toml::Value = toml::from_str(include_str!(
        "../../../src/shared/historical/config/fixtures/runtime.toml"
    ))
    .unwrap();
    value["resources"] = toml::Value::try_from(&config.resources).unwrap();
    value["schema_version"] = toml::Value::Integer(1);
    fs::write(
        run.path.join("runtime.toml"),
        toml::to_string(&value).unwrap(),
    )
    .unwrap();
    run.prepare(&b, &config).unwrap();
    // prepare redirects a copy; persist the resulting authoritative subset.
    b = finthesis_engine::historical::config::read_prepared_batch(
        run.path.join("selected-batch.json"),
        support::root(),
    )
    .unwrap();
    (run, b)
}
fn invoke(run: &TestRun, args: &[&str]) -> (std::process::Output, Value) {
    invoke_at(run, &support::root(), args)
}
fn invoke_at(run: &TestRun, project: &Path, args: &[&str]) -> (std::process::Output, Value) {
    let output = Command::new(env!("CARGO_BIN_EXE_finthesis-normalize"))
        .current_dir("/")
        .arg("--project-root")
        .arg(project)
        .arg("--profiles-root")
        .arg(support::root().join("data/.config/engine/normalize"))
        .arg("--config")
        .arg(run.path.join("runtime.toml"))
        .args(args)
        .output()
        .unwrap();
    let value = serde_json::from_slice(&output.stdout).unwrap_or_else(|e| {
        panic!(
            "invalid JSON stdout: {e}; stdout={} stderr={}",
            String::from_utf8_lossy(&output.stdout),
            String::from_utf8_lossy(&output.stderr)
        )
    });
    (output, value)
}
fn batch_path(run: &TestRun) -> String {
    run.path.join("selected-batch.json").display().to_string()
}
#[test]
fn batch_cli_commits_exact_identities_and_clean_json() {
    let (mut run, b) = fixture(false);
    let (o, v) = invoke(&run, &["--batch", &batch_path(&run)]);
    assert!(o.status.success(), "{}", String::from_utf8_lossy(&o.stderr));
    assert_eq!(v["kind"], "normalization_result");
    assert_eq!(v["schema_version"], 1);
    assert_eq!(v["run_id"], b.run_id);
    assert_eq!(v["status"], "complete");
    assert_eq!(v["jobs"][0]["job_id"], 9007199254740993u64);
    assert_eq!(v["jobs"][0]["dataset_id"], 9007199254740995u64);
    assert_eq!(v["jobs"][0]["events_written"], 1);
    assert!(v["jobs"][0]["failure_report_path"].is_null());
    let r: NormalizationResponse = serde_json::from_value(v).unwrap();
    let internal:ProcessingResult=serde_json::from_value(json!({"protocol_version":1,"job_id":r.jobs[0].job_id,"dataset_id":r.jobs[0].dataset_id,"status":r.jobs[0].status,"manifest_path":r.jobs[0].manifest_path,"failure_report_path":null,"events_written":r.jobs[0].events_written,"files_written":r.jobs[0].files_written,"start_timestamp_ns":r.jobs[0].start_timestamp_ns,"end_timestamp_ns":r.jobs[0].end_timestamp_ns,"failure":null})).unwrap();
    support::assertions::committed(&run, &b.jobs[0], &internal).unwrap();
    let snapshot: Value = serde_json::from_slice(
        &fs::read(b.jobs[0].output.dataset_path.join("processing-job.json")).unwrap(),
    )
    .unwrap();
    assert_eq!(
        snapshot["tasks"][0]["raw_schema"]["marketforge_source"]["instrument_namespace"],
        b.instrument_namespace
    );
    run.finish(&Ok(())).unwrap();
}
#[test]
fn mixed_batch_nonzero_preserves_success_and_failure_report() {
    let (mut run, b) = fixture(true);
    let (o, v) = invoke(&run, &["--batch", &batch_path(&run)]);
    assert!(!o.status.success());
    assert_eq!(v["status"], "failed");
    assert_eq!(
        v["summary"],
        json!({"jobs_total":2,"jobs_complete":1,"jobs_failed":1,"jobs_not_reported":0})
    );
    assert_eq!(v["jobs"][0]["status"], "complete");
    assert_eq!(v["jobs"][1]["status"], "failed");
    assert!(v["jobs"][1]["manifest_path"].is_null());
    assert!(Path::new(v["jobs"][1]["failure_report_path"].as_str().unwrap()).is_file());
    assert!(!b.jobs[1].output.dataset_path.exists());
    let failure: Value = serde_json::from_slice(
        &fs::read(v["jobs"][1]["failure_report_path"].as_str().unwrap()).unwrap(),
    )
    .unwrap();
    assert_eq!(failure["error_code"], "missing_source");
    assert_eq!(failure["job_id"], b.jobs[1].job_id.0);
    run.finish(&Ok(())).unwrap();
}
#[test]
fn legacy_modes_use_envelope_and_consistent_redirection() {
    let (mut run, b) = fixture(false);
    let config = run.runtime(Default::default()).unwrap();
    let resolved = run.prepare(&b, &config).unwrap();
    let directory = run.path.join("jobs");
    fs::create_dir(&directory).unwrap();
    let path = directory.join("one.json");
    fs::write(&path, serde_json::to_vec(&resolved.jobs[0]).unwrap()).unwrap();
    for (mode, input, suffix) in [
        ("--job", path.as_path(), "single"),
        ("--jobs-dir", directory.as_path(), "directory"),
    ] {
        let root = run.path.join(suffix);
        let (o, v) = invoke(
            &run,
            &[
                mode,
                input.to_str().unwrap(),
                "--output-root",
                root.to_str().unwrap(),
            ],
        );
        assert!(o.status.success(), "{}", String::from_utf8_lossy(&o.stderr));
        assert_eq!(v["status"], "complete");
        assert!(v["run_id"].is_null());
        assert_eq!(v["summary"]["jobs_total"], 1);
        assert!(Path::new(v["jobs"][0]["manifest_path"].as_str().unwrap()).starts_with(&root));
    }
    run.finish(&Ok(())).unwrap();
}
#[test]
fn invalid_inputs_and_runtime_return_nonzero_without_fabricated_jobs() {
    let (mut run, mut b) = fixture(false);
    b.schema_version = 99;
    let bad = run.path.join("bad.json");
    fs::write(&bad, serde_json::to_vec(&b).unwrap()).unwrap();
    let (o, v) = invoke(&run, &["--batch", bad.to_str().unwrap()]);
    assert!(!o.status.success());
    assert_eq!(v["status"], "failed");
    assert_eq!(v["jobs"], json!([]));
    assert!(!v["error"].is_null());
    fs::write(run.path.join("runtime.toml"), "schema_version=99").unwrap();
    let (o, v) = invoke(&run, &["--batch", &batch_path(&run)]);
    assert!(!o.status.success());
    assert_eq!(v["summary"]["jobs_not_reported"], 1);
    assert_eq!(v["run_id"], b.run_id);
    for args in [
        vec![],
        vec!["--batch", "one", "--job", "two"],
        vec!["--batch", "one", "--jobs-dir", "two"],
        vec!["--job", "one", "--jobs-dir", "two"],
    ] {
        let o = Command::new(env!("CARGO_BIN_EXE_finthesis-normalize"))
            .args(args)
            .output()
            .unwrap();
        assert!(!o.status.success());
    }
    run.finish(&Ok(())).unwrap();
}
#[test]
fn relative_batch_input_and_existing_dataset_protection() {
    let (mut run, b) = fixture(false);
    let (o, v) = invoke_at(&run, &run.path, &["--batch", "selected-batch.json"]);
    assert!(o.status.success());
    let manifest = v["jobs"][0]["manifest_path"].as_str().unwrap();
    let before = fs::read(manifest).unwrap();
    let (o, v) = invoke_at(&run, &run.path, &["--batch", "selected-batch.json"]);
    assert!(!o.status.success());
    assert_eq!(v["status"], "failed");
    assert_eq!(fs::read(manifest).unwrap(), before);
    assert_eq!(b.jobs.len(), 1);
    run.finish(&Ok(())).unwrap();
}
#[test]
fn response_accounts_for_unreported_jobs_and_exact_failures() {
    use finthesis_engine::historical::job::{DatasetId, JobId};
    let failed = ProcessingResult::failed(
        JobId(u64::MAX),
        DatasetId(u64::MAX),
        ProcessingErrorCode::OutputFailure,
        "synthetic failure",
    );
    let response = NormalizationResponse::new(
        Some("run".into()),
        3,
        vec![failed],
        Some(NormalizationError {
            context: None,
            code: "execution_error".into(),
            message: "session stopped".into(),
        }),
    );
    assert_eq!(response.status, ProcessingStatus::Failed);
    assert_eq!(response.summary.jobs_not_reported, 2);
    let v = serde_json::to_value(response).unwrap();
    assert_eq!(v["jobs"][0]["job_id"], u64::MAX);
    assert!(v["jobs"][0]["failure_report_path"].is_null());
}
#[cfg(unix)]
#[test]
fn manifest_discovery_rejects_symlink_artifacts() {
    let (mut run, _) = fixture(false);
    let directory = run.path.join("malicious/trades");
    fs::create_dir_all(&directory).unwrap();
    std::os::unix::fs::symlink(
        run.path.join("trade.csv.gz"),
        directory.join("part-0.parquet"),
    )
    .unwrap();
    assert!(
        finthesis_engine::historical::normalize::manifest::inspect_parquet_files(
            directory.parent().unwrap()
        )
        .unwrap_err()
        .to_string()
        .contains("symlink")
    );
    run.finish(&Ok(())).unwrap();
}
#[test]
fn successful_depth_batch_preserves_auxiliary_artifacts() {
    let (mut run, b) = fixture(true);
    let input = &b.jobs[1].tasks[0].input_path;
    let mut zip = zip::ZipWriter::new(fs::File::create(input).unwrap());
    zip.start_file("sample.data", zip::write::SimpleFileOptions::default())
        .unwrap();
    let snapshot = json!({"type":"snapshot","ts":1250,"cts":1250,"data":{"s":b.jobs[1].tasks[0].symbol.as_ref().unwrap(),"u":10,"seq":1,"b":[["200","2"]],"a":[["400","3"]]}});
    writeln!(zip, "{snapshot}").unwrap();
    zip.finish().unwrap();
    let (o, v) = invoke(
        &run,
        &["--batch", &batch_path(&run), "--registration-evidence"],
    );
    assert!(o.status.success(), "{}", String::from_utf8_lossy(&o.stderr));
    assert_eq!(v["summary"]["jobs_complete"], 2);
    let path = v["jobs"][1]["manifest_path"].as_str().unwrap();
    let manifest: Value = serde_json::from_slice(&fs::read(path).unwrap()).unwrap();
    assert_eq!(manifest["events_written"], 2);
    assert_eq!(manifest["auxiliary_files"].as_array().unwrap().len(), 3);
    for file in manifest["auxiliary_files"].as_array().unwrap() {
        assert!(
            Path::new(path)
                .parent()
                .unwrap()
                .join(file["path"].as_str().unwrap())
                .is_file()
        );
    }
    let evidence = &v["jobs"][1]["registration_evidence"];
    let primary = manifest["files"][0]["path"].as_str().unwrap();
    let selected = check_publication(
        Path::new(path).parent().unwrap(),
        &["--primary-file", primary],
    );
    assert!(
        selected.status.success(),
        "{}",
        String::from_utf8_lossy(&selected.stderr)
    );
    let mut selected_evidence: Value = serde_json::from_slice(&selected.stdout).unwrap();
    let identity = selected_evidence["file_summaries"][0]
        .as_object_mut()
        .unwrap()
        .remove("physical_identity")
        .unwrap();
    assert_eq!(identity.as_array().unwrap().len(), 2);
    assert_eq!(&selected_evidence, evidence);
    let root = Path::new(path).parent().unwrap();
    fs::remove_file(root.join(manifest["auxiliary_files"][0]["path"].as_str().unwrap())).unwrap();
    assert!(
        !check_publication(root, &["--primary-file", primary])
            .status
            .success()
    );
    run.finish(&Ok(())).unwrap();
}

#[test]
fn batch_cli_diagnostics_keep_stdout_structured() {
    let (mut run, batch) = fixture(false);
    let path = run.path.join("runtime.toml");
    let mut value: toml::Value = toml::from_str(&fs::read_to_string(&path).unwrap()).unwrap();
    value.as_table_mut().unwrap().insert(
        "diagnostics".into(),
        toml::Value::try_from(
            finthesis_engine::shared::historical::config::DiagnosticsConfig {
                mode: finthesis_engine::shared::historical::config::DiagnosticsMode::Basic,
                interval_ms: 100,
            },
        )
        .unwrap(),
    );
    fs::write(&path, toml::to_string(&value).unwrap()).unwrap();
    let (output, response) = invoke(&run, &["--batch", &batch_path(&run)]);
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    assert_eq!(response["status"], "complete");
    assert!(String::from_utf8_lossy(&output.stderr).contains("normalization diagnostics started"));
    let parent = batch.jobs[0].output.staging_path.parent().unwrap();
    let report = fs::read_dir(parent)
        .unwrap()
        .filter_map(|e| e.ok())
        .find(|e| e.file_name().to_string_lossy().starts_with("performance-"))
        .unwrap()
        .path()
        .join("performance.json");
    let report: Value = serde_json::from_slice(&fs::read(report).unwrap()).unwrap();
    assert_eq!(report["status"], "committed");
    assert_eq!(report["schema_version"], 1);
    run.finish(&Ok(())).unwrap();
}

#[test]
fn managed_output_is_advertised_and_writes_the_same_result_protocol() {
    let (mut run, batch) = fixture(false);
    let (_, protocol) = invoke(&run, &["--protocol"]);
    assert_eq!(protocol["managed_output"], true);
    let result = run.path.join("engine-result.json");
    let output = Command::new(env!("CARGO_BIN_EXE_finthesis-normalize"))
        .arg("--project-root")
        .arg(support::root())
        .arg("--config")
        .arg(run.path.join("runtime.toml"))
        .args([
            "--batch",
            &batch_path(&run),
            "--managed-output",
            "--result-file",
        ])
        .arg(&result)
        .output()
        .unwrap();
    assert!(output.status.success(), "{output:?}");
    assert!(output.stdout.is_empty());
    let response: NormalizationResponse =
        serde_json::from_slice(&fs::read(result).unwrap()).unwrap();
    assert_eq!(response.schema_version, 1);
    assert_eq!(response.kind, "normalization_result");
    assert_eq!(response.run_id, Some(batch.run_id));
    assert_eq!(response.jobs[0].events_written, 1);
    run.finish(&Ok(())).unwrap();
}

#[test]
fn forge_renders_retained_normalization_results() {
    let Some(python) = std::env::var_os("FINTHESIS_FORGE_TEST_PYTHON") else {
        return;
    };
    for mode in ["forge", "forge-json"] {
        let (mut run, _batch) = fixture(false);
        let project = support::root();
        let output = Command::new(&python)
            .env("PYTHONPATH", &project)
            .arg(
                Path::new(env!("CARGO_MANIFEST_DIR"))
                    .join("tests/historical/normalize/forge_cli.py"),
            )
            .arg(mode)
            .arg(env!("CARGO_BIN_EXE_finthesis-normalize"))
            .arg("--project-root")
            .arg(support::root())
            .arg("--config")
            .arg(run.path.join("runtime.toml"))
            .args(["--batch", &batch_path(&run)])
            .output()
            .unwrap();
        assert!(output.status.success(), "{mode}: {output:?}");
        run.finish(&Ok(())).unwrap();
    }
}

#[cfg(feature = "monitor-tui")]
#[test]
fn normalization_monitor_preserves_result_file_for_success_partial_failure_and_cancel() {
    for mode in [
        "normalization",
        "cancel",
        "detached-complete",
        "detached-failed",
    ] {
        let (mut run, batch) = fixture(mode == "detached-failed");
        if mode == "cancel" {
            let mut gzip = flate2::write::GzEncoder::new(
                fs::File::create(&batch.jobs[0].tasks[0].input_path).unwrap(),
                flate2::Compression::fast(),
            );
            gzip.write_all(b"id,timestamp,price,volume,side,rpi\n")
                .unwrap();
            for id in 0..100_000 {
                writeln!(gzip, "{id},{},200,3,buy,0", 1250 + id).unwrap();
            }
            gzip.finish().unwrap();
        }
        let receipt = run.path.join("engine-result.json");
        let mut command = Command::new("python3");
        command
            .arg(Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/historical/support/monitor.py"))
            .arg(mode)
            .arg(env!("CARGO_BIN_EXE_finthesis-normalize"))
            .arg("--project-root")
            .arg(support::root())
            .arg("--config")
            .arg(run.path.join("runtime.toml"))
            .args(["--batch", &batch_path(&run), "--result-file"])
            .arg(&receipt);
        if mode != "normalization" {
            command.arg("--managed-output");
        }
        let output = command.output().unwrap();
        assert!(
            output.status.success(),
            "{mode}: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let response: Value = serde_json::from_slice(&fs::read(receipt).unwrap()).unwrap();
        assert_eq!(response["kind"], "normalization_result");
        assert_eq!(response["run_id"], batch.run_id);
        if mode != "cancel" {
            assert_eq!(response["jobs"][0]["job_id"], 9007199254740993_u64);
            assert_eq!(response["jobs"][0]["events_written"], 1);
            assert!(Path::new(response["jobs"][0]["manifest_path"].as_str().unwrap()).is_file());
        }
        if mode == "detached-failed" {
            assert_eq!(
                response["summary"],
                json!({"jobs_total":2,"jobs_complete":1,"jobs_failed":1,"jobs_not_reported":0})
            );
            assert!(
                Path::new(response["jobs"][1]["failure_report_path"].as_str().unwrap()).is_file()
            );
        }
        run.finish(&Ok(())).unwrap();
    }
}

fn check_publication(root: &Path, args: &[&str]) -> std::process::Output {
    Command::new(env!("CARGO_BIN_EXE_finthesis-normalize"))
        .current_dir("/")
        .arg("--validate-dataset")
        .arg(root)
        .arg("--registration-evidence")
        .args(args)
        .output()
        .unwrap()
}

#[test]
fn engine_binds_raw_pins_and_reopens_a_committed_publication_without_raw_data() {
    use finthesis_engine::historical::normalize::manifest::file_sha256;
    let (mut run, batch) = fixture(false);
    let source = &batch.jobs[0].tasks[0].input_path;
    let digest = file_sha256(source).unwrap();
    let raw = json!({source.to_str().unwrap():digest});
    let pins = run.path.join("pins.json");
    fs::write(
        &pins,
        serde_json::to_vec(&json!({"9007199254740993":raw})).unwrap(),
    )
    .unwrap();
    let batch_name = batch_path(&run);
    let arguments = [
        "--batch",
        &batch_name,
        "--registration-evidence",
        "--raw-root",
        run.path.to_str().unwrap(),
        "--raw-pins",
        pins.to_str().unwrap(),
    ];
    let (result, response) = invoke(&run, &arguments);
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let evidence = &response["jobs"][0]["registration_evidence"];
    assert_eq!(evidence["verified"], true);
    assert_eq!(evidence["registration_version"], 1);
    assert_eq!(evidence["raw_sha256"], raw);
    let effective: Value = serde_json::from_slice(
        &fs::read(
            batch.jobs[0]
                .output
                .dataset_path
                .join("processing-runtime.json"),
        )
        .unwrap(),
    )
    .unwrap();
    assert_eq!(evidence["effective_runtime"], effective);
    assert_eq!(
        evidence["raw_size"][source.to_str().unwrap()],
        fs::metadata(source).unwrap().len()
    );
    assert_eq!(
        evidence["publication_checksums_sha256"],
        file_sha256(
            &batch.jobs[0]
                .output
                .dataset_path
                .join("publication-checksums.json")
        )
        .unwrap()
    );
    assert!(
        evidence["file_summaries"][0]
            .get("physical_identity")
            .is_none()
    );
    assert_eq!(evidence["engine_dataset_id"], "9007199254740995");
    assert_eq!(
        evidence["submitted_sha256"],
        file_sha256(Path::new(&batch_name)).unwrap()
    );
    assert_eq!(
        evidence["file_summaries"][0]["source_paths"],
        json!([source])
    );
    assert_eq!(
        evidence["file_summaries"][0]["source_task_ids"],
        evidence["manifest"]["source_tasks"]
    );
    assert_eq!(
        evidence["file_summaries"][0]["memberships"][0]["symbol"],
        "BTCUSDT"
    );
    let root = Path::new(evidence["path"].as_str().unwrap());
    let recovered = check_publication(root, &["--raw-root", run.path.to_str().unwrap()]);
    assert!(
        recovered.status.success(),
        "{}",
        String::from_utf8_lossy(&recovered.stderr)
    );
    assert_eq!(
        serde_json::from_slice::<Value>(&recovered.stdout).unwrap(),
        *evidence
    );
    fs::remove_file(source).unwrap();
    assert!(
        !check_publication(root, &["--raw-root", run.path.to_str().unwrap()])
            .status
            .success()
    );
    let inspect = check_publication(root, &[]);
    assert!(inspect.status.success());
    assert!(
        serde_json::from_slice::<Value>(&inspect.stdout)
            .unwrap()
            .get("raw_sha256")
            .is_none()
    );
    let primary = evidence["manifest"]["files"][0]["path"].as_str().unwrap();
    let selected = check_publication(root, &["--primary-file", primary]);
    assert!(selected.status.success());
    use std::os::unix::fs::MetadataExt;
    let stat = fs::metadata(root.join(primary)).unwrap();
    let transient: Value = serde_json::from_slice(&selected.stdout).unwrap();
    assert_eq!(
        transient["file_summaries"][0]["physical_identity"],
        json!([stat.dev(), stat.ino()])
    );
    assert!(
        !check_publication(root, &["--primary-file", "../wrong"])
            .status
            .success()
    );
    let mut payload = fs::read(root.join(primary)).unwrap();
    payload[0] ^= 1;
    fs::write(root.join(primary), payload).unwrap();
    assert!(
        !check_publication(root, &["--primary-file", primary])
            .status
            .success()
    );
    assert!(!check_publication(root, &[]).status.success());
    run.finish(&Ok(())).unwrap();
}

#[test]
fn changed_or_misdirected_raw_pins_prevent_writes_and_bounded_discovery() {
    use finthesis_engine::historical::normalize::manifest::file_sha256;
    let (mut run, batch) = fixture(false);
    let source = &batch.jobs[0].tasks[0].input_path;
    let pins = run.path.join("pins.json");
    let digest = file_sha256(source).unwrap();
    fs::write(
        &pins,
        serde_json::to_vec(&json!({"9007199254740993":{source.to_str().unwrap():digest}})).unwrap(),
    )
    .unwrap();
    let original = fs::read(source).unwrap();
    let mut modified = original.clone();
    modified[4] ^= 1;
    fs::write(source, modified).unwrap();
    let arguments = [
        "--raw-root",
        run.path.to_str().unwrap(),
        "--raw-pins",
        pins.to_str().unwrap(),
    ];
    for mode in ["--resolve-batch", "--validate-batch", "--batch"] {
        let response = Command::new(env!("CARGO_BIN_EXE_finthesis-normalize"))
            .arg("--project-root")
            .arg(support::root())
            .arg("--config")
            .arg(run.path.join("runtime.toml"))
            .arg(mode)
            .arg(batch_path(&run))
            .args(arguments)
            .output()
            .unwrap();
        assert!(!response.status.success());
        assert!(String::from_utf8_lossy(&response.stderr).contains("registry pins"));
    }
    fs::write(source, original).unwrap();
    fs::write(
        &pins,
        serde_json::to_vec(&json!({"1":{source.to_str().unwrap():digest}})).unwrap(),
    )
    .unwrap();
    let (result, _) = invoke(
        &run,
        &[&["--batch", &batch_path(&run)][..], &arguments].concat(),
    );
    assert!(!result.status.success());
    assert!(!batch.jobs[0].output.dataset_path.exists());
    assert!(!batch.jobs[0].output.staging_path.exists());
    run.finish(&Ok(())).unwrap();
}

#[test]
fn verify_legacy_publication_requires_sidecars_provenance_and_supported_ownership() {
    use finthesis_engine::historical::normalize::manifest::file_sha256;
    let (mut run, batch) = fixture(false);
    let (result, response) = invoke(&run, &["--batch", &batch_path(&run)]);
    assert!(result.status.success());
    assert!(response["jobs"][0].get("registration_evidence").is_none());
    let root = &batch.jobs[0].output.dataset_path;
    assert!(check_publication(root, &[]).status.success());
    let sidecar = root.join("publication-checksums.json");
    let mut hashes: Value = serde_json::from_slice(&fs::read(&sidecar).unwrap()).unwrap();
    fs::remove_file(&sidecar).unwrap();
    assert!(!check_publication(root, &[]).status.success());
    fs::write(&sidecar, serde_json::to_vec(&hashes).unwrap()).unwrap();
    // Legacy provenance files are mandatory even when the publication
    // checksum map does not inventory them individually.
    for name in ["processing-runtime.sha256", "processing-job.sha256"] {
        let path = root.join(name);
        let original = fs::read(&path).unwrap();
        fs::write(&path, "incorrect").unwrap();
        assert!(!check_publication(root, &[]).status.success());
        fs::write(&path, original).unwrap();
        hashes[name] = json!(file_sha256(&path).unwrap());
    }
    fs::write(&sidecar, serde_json::to_vec(&hashes).unwrap()).unwrap();
    assert!(check_publication(root, &[]).status.success());
    let manifest = root.join("manifest.json");
    let original: Value = serde_json::from_slice(&fs::read(&manifest).unwrap()).unwrap();
    let name = original["files"][0]["path"].as_str().unwrap();
    let symlinked = root.join(name);
    let alternative = run.path.join("same-bytes.parquet");
    fs::rename(&symlinked, &alternative).unwrap();
    std::os::unix::fs::symlink(&alternative, &symlinked).unwrap();
    assert!(
        !check_publication(root, &["--primary-file", name])
            .status
            .success()
    );
    fs::remove_file(&symlinked).unwrap();
    fs::rename(&alternative, &symlinked).unwrap();
    assert!(
        check_publication(root, &["--primary-file", name])
            .status
            .success()
    );
    for (field, invalid) in [
        ("protocol_version", json!(6)),
        ("events_written", json!(7)),
        ("integrity_status", json!("failed")),
        ("source_tasks", json!([u64::MAX])),
        ("instrument_namespace", json!("unrelated")),
    ] {
        let mut modified = original.clone();
        modified[field] = invalid;
        fs::write(&manifest, serde_json::to_vec(&modified).unwrap()).unwrap();
        hashes["manifest.json"] = json!(file_sha256(&manifest).unwrap());
        fs::write(&sidecar, serde_json::to_vec(&hashes).unwrap()).unwrap();
        assert!(!check_publication(root, &[]).status.success(), "{field}");
    }
    run.finish(&Ok(())).unwrap();
}
