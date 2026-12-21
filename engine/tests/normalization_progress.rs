//! Headless processing telemetry, failure retention and reproducibility.
use finthesis_engine as fixture_engine;
use finthesis_engine::historical::normalize::{
    ProcessingStatus, execute_processing_job_with_progress,
    progress::{ProgressEvent, ProgressReporter, ProgressTaskId},
};
use finthesis_engine::{historical, shared};
use std::{sync::mpsc, thread, time::Duration};
#[path = "historical/support/normalization_fixture.rs"]
mod normalization_fixture;
use normalization_fixture::bybit_spot_trade_job;
fn fixture_runtime() -> std::path::PathBuf {
    std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("src/shared/historical/config/fixtures/runtime.toml")
}

fn id(n: u64) -> ProgressTaskId {
    ProgressTaskId::new(1001, n)
}
fn complete(n: u64, read: u64) -> ProgressEvent {
    ProgressEvent::TaskCompleted {
        id: id(n),
        records_read: read,
        records_written: read.saturating_sub(1),
        records_rejected: 1,
    }
}
fn start(n: u64) -> ProgressEvent {
    ProgressEvent::TaskStarted {
        id: id(n),
        exchange: "Bybit".into(),
        instrument: "BTCUSDT".into(),
        content_type: "Trades".into(),
        source: "/very/long/path.csv.gz".into(),
    }
}

#[test]
fn task_phase_follows_the_selected_unit_and_separates_routing_counts() {
    let (sender, _receiver) = mpsc::channel();
    let reporter = ProgressReporter::new(sender);
    let state = reporter.state();
    reporter.phase(id(0), "internal-unit", "routing");
    state
        .register_task(id(0))
        .routing_records
        .store(900, std::sync::atomic::Ordering::Relaxed);
    let task = state.task_snapshot(id(0)).unwrap();
    assert_eq!(task.routing_records, 900);
    assert_eq!(task.records_read, 0);
    reporter.stream_phase(1001, "other-unit", "unrelated");
    assert_eq!(state.task_phase(id(0)).unwrap().0, "routing");
    reporter.stream_phase(1001, "internal-unit", "reconciliation");
    assert_eq!(state.task_phase(id(0)).unwrap().0, "reconciliation");
    reporter.phase(id(0), "concrete-unit", "output preparation");
    reporter.stream_phase(1001, "concrete-unit", "depth replay");
    assert_eq!(state.task_phase(id(0)).unwrap().0, "depth replay");
    reporter.stream_phase(1001, "", "publication");
    assert_eq!(state.task_phase(id(0)).unwrap().0, "publication");
    assert!(
        ProgressReporter::disabled()
            .state()
            .task_phase(id(0))
            .is_none()
    );
}

#[test]
fn coalesced_telemetry_is_bounded_and_terminal_outcomes_survive_a_burst() {
    let reporter = ProgressReporter::coalesced();
    for _ in 0..100_000 {
        reporter.emit(start(0));
    }
    reporter.emit(complete(0, 42));
    reporter.emit(start(0)); // Delayed start cannot replace the terminal outcome.
    reporter.emit(ProgressEvent::JobOutcome {
        job_id: 1001,
        events_written: 0,
        success: false,
        message: Some("stream reconciliation rejected ambiguous identity".into()),
        manifest_path: None,
        failure_report_path: Some("staging/failure.json".into()),
    });
    reporter.finished(false);
    let state = reporter.state();

    let mut events = Vec::new();
    while state.has_pending_events() {
        let next = state.take_events(1);
        assert_eq!(next.len(), 1);
        events.extend(next);
    }
    assert!(matches!(&events[..], [
        ProgressEvent::TaskCompleted { records_read: 42, .. },
        ProgressEvent::JobOutcome {success:false, message:Some(message), ..},
        ProgressEvent::Finished {success:false},
    ] if message.contains("ambiguous identity")));
}
#[cfg(feature = "normalization-test-hooks")]
#[test]
fn progress_reporting_preserves_replay_output_and_staging_counts() {
    use crate::historical::normalize::{execute_processing_job, manifest::DatasetManifest};
    use crate::shared::io::container::SourceContainer;
    use std::sync::{
        Mutex,
        atomic::{AtomicBool, Ordering},
    };
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap();
    let mut config =
        crate::historical::normalize::load_processing_config(fixture_runtime(), root).unwrap();
    let mut job = bybit_spot_trade_job(&config).unwrap();
    let workspace = tempfile::tempdir().unwrap();
    let path = workspace.path().to_owned();
    config.resources.scratch_path = path.join("scratch");
    let template = job.tasks[0].clone();
    job.tasks = (0..48)
        .map(|i| {
            let mut t = template.clone();
            t.task_id.0 = i + 1;
            t.input_path = path.join(format!("input-{i}.csv"));
            t.source_compression = SourceContainer::Plain;
            std::fs::write(
                &t.input_path,
                format!(
                    "id,timestamp,price,volume,side,rpi\n{},{},200,3,buy,0\n",
                    i + 1,
                    1000 + i * 1000
                ),
            )
            .unwrap();
            t
        })
        .collect();
    job.output.staging_path = path.join("live-staging");
    job.output.dataset_path = path.join("live");
    let reporter = ProgressReporter::coalesced();
    let (reached_tx, reached_rx) = mpsc::sync_channel(1);
    let (release_tx, release_rx) = mpsc::sync_channel(1);
    let release_rx = Mutex::new(release_rx);
    let once = AtomicBool::new(false);
    reporter.set_phase_hook(move |_, _, _, phase| {
        if phase == "chronological append into Parquet writer" && !once.swap(true, Ordering::SeqCst)
        {
            reached_tx.send(()).unwrap();
            release_rx.lock().unwrap().recv().unwrap();
        }
    });
    let state = reporter.state();
    let live_job = job.clone();
    let live_config = config.clone();
    let worker = thread::spawn(move || {
        execute_processing_job_with_progress(&live_job, &live_config, &reporter).unwrap()
    });
    reached_rx
        .recv_timeout(Duration::from_secs(15))
        .expect("real worker reached replay barrier");

    let snapshots = state.snapshots();
    assert_eq!(
        snapshots
            .values()
            .map(|task| task.records_read)
            .sum::<u64>(),
        48
    );
    assert_eq!(
        snapshots
            .values()
            .map(|task| task.staged_rows.unwrap())
            .sum::<u64>(),
        0
    );
    assert!(snapshots.keys().any(|id| {
        state
            .task_phase(*id)
            .is_some_and(|(phase, _)| phase.contains("append into Parquet"))
    }));
    release_tx.send(()).unwrap();
    let live = worker.join().unwrap();
    assert_eq!(
        live.status,
        ProcessingStatus::Complete,
        "{:?}",
        live.failure
    );
    assert_eq!(live.events_written, 48);
    job.output.staging_path = path.join("plain-staging");
    job.output.dataset_path = path.join("plain");
    let plain = execute_processing_job(&job, &config).unwrap();
    assert_eq!(plain.status, live.status);
    assert_eq!(plain.events_written, 48);
    assert_eq!(plain.events_written, live.events_written);
    let a: DatasetManifest =
        serde_json::from_reader(std::fs::File::open(live.manifest_path.unwrap()).unwrap()).unwrap();
    let b: DatasetManifest =
        serde_json::from_reader(std::fs::File::open(plain.manifest_path.unwrap()).unwrap())
            .unwrap();
    assert_eq!(a.processing_metrics, b.processing_metrics);
    for file in a.files {
        assert_eq!(
            std::fs::read(path.join("live").join(&file.path)).unwrap(),
            std::fs::read(path.join("plain").join(&file.path)).unwrap()
        );
    }
}

#[test]
fn concurrent_report_quota_failure_drains_without_deadlock_and_keeps_metrics() {
    use crate::historical::normalize::{
        failure::ProcessingFailureReport, session::execute_processing_session_with_progress,
    };
    use crate::shared::io::container::SourceContainer;
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap();
    let mut config =
        crate::historical::normalize::load_processing_config(fixture_runtime(), root).unwrap();
    let mut job = bybit_spot_trade_job(&config).unwrap();
    let workspace = tempfile::tempdir().unwrap();
    let path = workspace.path().to_owned();
    config.resources.scratch_path = path.join("scratch");
    config.resources.scratch_budget_bytes = 1;
    config.resources.workers = 2;
    let template = job.tasks[0].clone();
    job.tasks = (0..16)
        .map(|i| {
            let mut t = template.clone();
            t.task_id.0 = i + 1;
            t.instrument_id += i as i64;
            t.source_compression = SourceContainer::Plain;
            t.input_path = path.join(format!("input-{i}.csv"));
            std::fs::write(
                &t.input_path,
                "id,timestamp,price,volume,side,rpi\n1,1000,200,3,buy,0\n",
            )
            .unwrap();
            t
        })
        .collect();
    job.output.staging_path = path.join("staging");
    job.output.dataset_path = path.join("dataset");
    let reporter = ProgressReporter::coalesced();
    let state = reporter.state();
    let (done_tx, done_rx) = mpsc::sync_channel(1);
    let worker = thread::spawn(move || {
        done_tx
            .send(execute_processing_session_with_progress(
                &[job],
                &config,
                &reporter,
            ))
            .unwrap()
    });
    let result = done_rx
        .recv_timeout(Duration::from_secs(15))
        .expect("quota failure must drain without blocked workers")
        .unwrap();
    worker.join().unwrap();
    assert_eq!(result.jobs[0].status, ProcessingStatus::Failed);
    assert!(result.jobs[0].manifest_path.is_none());
    assert!(
        result.jobs[0]
            .failure
            .as_ref()
            .unwrap()
            .message
            .contains("scratch bytes")
    );
    let report: ProcessingFailureReport = serde_json::from_reader(
        std::fs::File::open(result.jobs[0].failure_report_path.as_ref().unwrap()).unwrap(),
    )
    .unwrap();
    assert!((1..=2).contains(&report.processing_metrics.counters.records_read));
    assert!(
        report
            .processing_metrics
            .scoped_integrity
            .global
            .invalid_record
            .eligible
            > 0
    );
    assert_eq!(report.processing_metrics.tasks.len(), 16);
    assert!(
        state
            .take_events(100)
            .iter()
            .any(|e| matches!(e, ProgressEvent::JobOutcome { success: false, .. }))
    );
}

#[test]
fn real_stream_rejection_preserves_spilled_failure_reports_without_failed_inputs() {
    stream_rejection_evidence(false);
}
#[cfg(feature = "normalization-test-hooks")]
#[test]
fn failed_failure_json_preserves_existing_observation_evidence_and_original_error() {
    stream_rejection_evidence(true);
}
fn stream_rejection_evidence(block_failure_report: bool) {
    use crate::historical::normalize::failure::ProcessingFailureReport;
    use crate::shared::io::container::SourceContainer;
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap();
    let mut config =
        crate::historical::normalize::load_processing_config(fixture_runtime(), root).unwrap();
    // This is a strict rejection/lifecycle fixture. Do not inherit a user's
    // experimental source-preference setting from the deployment configuration.
    config.reconciliation.trades.overlap_policy =
        crate::shared::historical::policies::TradeOverlap::Strict;
    let mut job = bybit_spot_trade_job(&config).unwrap();
    let workspace = tempfile::tempdir().unwrap();
    let path = workspace.path().to_owned();
    config.resources.scratch_path = path.join("scratch");
    let template = job.tasks[0].clone();
    job.tasks = (0..2)
        .map(|i| {
            let mut t = template.clone();
            t.task_id.0 = i + 1;
            t.source_compression = SourceContainer::Plain;
            t.input_path = path.join(format!("source-{i}.csv"));
            // The profile already establishes archive-local IDs. Equal intervals
            // cannot be automatically reconciled into a global identity domain.
            std::fs::write(
                &t.input_path,
                "id,timestamp,price,volume,side,rpi\n1,1000,200,3,buy,0\n",
            )
            .unwrap();
            t
        })
        .collect();
    job.output.staging_path = path.join("staging");
    job.output.dataset_path = path.join("dataset");
    let reporter = ProgressReporter::coalesced();
    #[cfg(feature = "normalization-test-hooks")]
    if block_failure_report {
        let staging = job.output.staging_path.clone();
        let moved = path.join("retained-staging");
        reporter.set_phase_hook(move |_, _, _, phase| {
            if phase == "reconciliation failed" {
                std::fs::rename(&staging, &moved).unwrap();
            }
        });
    }
    let result = execute_processing_job_with_progress(&job, &config, &reporter).unwrap();
    assert_eq!(result.status, ProcessingStatus::Failed);
    assert!(result.manifest_path.is_none());
    let events = reporter.state().take_events(100);
    assert!(
        !events
            .iter()
            .any(|e| matches!(e, ProgressEvent::TaskFailed { .. }))
    );
    assert!(
        events
            .iter()
            .any(|e| matches!(e, ProgressEvent::StreamFailed { .. }))
    );

    let snapshots = reporter.state().snapshots();
    assert_eq!(
        snapshots
            .values()
            .map(|task| task.records_read)
            .sum::<u64>(),
        2
    );
    assert_eq!(
        snapshots
            .values()
            .map(|task| task.staged_rows.unwrap())
            .sum::<u64>(),
        0
    );
    if block_failure_report {
        assert!(result.failure_report_path.is_none());
        let message = &result.failure.as_ref().unwrap().message;
        assert!(message.contains("ambiguous trade overlap"));
        assert!(message.contains("additionally failed to persist failure report"));
        assert_eq!(
            std::fs::read_dir(&config.resources.scratch_path)
                .unwrap()
                .filter_map(Result::ok)
                .filter(|e| e
                    .file_name()
                    .to_string_lossy()
                    .starts_with("normalize-report-"))
                .count(),
            2
        );
        return;
    }
    let report: ProcessingFailureReport =
        serde_json::from_reader(std::fs::File::open(result.failure_report_path.unwrap()).unwrap())
            .unwrap();
    assert_eq!(report.failed_task_id, None);
    assert!(report.error_message.contains("ambiguous trade overlap"));
    assert_eq!(report.processing_metrics.tasks.len(), 2);
    assert_eq!(report.processing_metrics.scoped_integrity.files.len(), 2);
    assert_eq!(report.processing_metrics.counters.rows_unpublished, 2);
    assert_eq!(
        std::fs::read_dir(config.resources.scratch_path)
            .unwrap()
            .count(),
        0
    );
}

#[test]
fn production_worker_sampler_publishes_without_an_input_record_delta() {
    use crate::historical::normalize::{metrics::ProcessingCounters, progress::WorkerProgress};
    let reporter = ProgressReporter::coalesced();
    let state = reporter.state();
    let mut worker = WorkerProgress::new(&reporter, id(0));
    let mut counters = ProcessingCounters {
        records_read: 10,
        records_processed: 10,
        ..Default::default()
    };
    worker.maybe_update(&counters);
    assert_eq!(state.task_snapshot(id(0)).unwrap().records_read, 10);
    counters.events_written = 7; // Same input count; later output progress.
    worker.maybe_update(&counters);
    assert_eq!(state.task_snapshot(id(0)).unwrap().records_written, 7);
}
