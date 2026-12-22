//! Execution of custom canonical normalization jobs: one streaming read of the
//! recording, typed column appends, atomic publication and exactly one
//! independent physical verification that yields the registration evidence.
//!
//! Integrity observations reuse the shared `ScopedIntegrityMetrics`
//! infrastructure; policy evaluation (thresholds and event-time windows) uses
//! the same evaluator as built-in trade and depth processing.

use std::{fs, io::Read, time::Instant};

use serde_json::json;
use sha2::{Digest, Sha256};

use crate::{
    historical::normalize::custom::{
        config::{CustomJob, CustomJobError, CustomJobResponse, SourceFormat},
        decode::{DecodeError, RawField, decode_payload, decode_timestamp},
        integrity::IntegrityRecorder,
        manifest::{
            CustomManifest, ManifestFile, ManifestInput, ManifestProfile, ManifestSchema,
            ManifestSpan, ManifestStream, container_code, write_manifest_and_publish,
        },
        plan::{CompiledPlan, Extract, SourceKey},
        verify::verify_custom_publication,
        writer::{CustomParquetWriter, RowValues, WrittenFile},
    },
    shared::{
        error::{FinThesisError, Result},
        io::source::{JsonlDecoder, JsonlError, with_validated_source_reader},
        validation::{IntegrityCategory, IntegrityObservationTrace},
    },
};

fn invalid(message: impl Into<String>) -> FinThesisError {
    FinThesisError::InvalidConfiguration(message.into())
}

/// Hash every byte read from the source while the record loop consumes it.
/// The digest covers the exact bytes processed, so a changed recording is
/// detected in the same single pass that normalized it.
struct CountingReader<'a> {
    inner: &'a mut dyn Read,
    hasher: &'a mut Sha256,
    bytes: &'a mut u64,
}

impl Read for CountingReader<'_> {
    fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        let count = self.inner.read(buf)?;
        self.hasher.update(&buf[..count]);
        *self.bytes += count as u64;
        Ok(count)
    }
}

fn hex_digest(hasher: &Sha256) -> String {
    let digest = hasher.clone().finalize();
    let mut text = String::with_capacity(digest.len() * 2);
    for byte in digest {
        text.push_str(&format!("{byte:02x}"));
    }
    text
}

fn verify_input_pin(plan: &CompiledPlan, bytes: u64, digest: &str) -> Result<()> {
    if let Some(expected) = &plan.source.input_sha256
        && expected != digest
    {
        return Err(invalid(format!(
            "registered recording changed since registration: expected digest {expected} but processed {digest}"
        )));
    }
    if let Some(expected) = plan.source.input_size_bytes
        && expected != bytes
    {
        return Err(invalid(format!(
            "registered recording size changed since registration: expected {expected} bytes but processed {bytes}"
        )));
    }
    Ok(())
}

/// Run accounting independent of integrity observations.
#[derive(Debug, Default)]
struct RunCounters {
    records_read: u64,
    accepted_records: u64,
    rejected_records: u64,
}

impl RunCounters {
    fn accept(&mut self) {
        self.accepted_records += 1;
    }

    fn reject(&mut self) {
        self.rejected_records += 1;
    }
}

enum RecordView<'a> {
    Csv(&'a csv::ByteRecord),
    Json(&'a serde_json::Value),
}

fn raw_field<'a>(view: &'a RecordView<'a>, extract: &Extract) -> RawField<'a> {
    match (view, extract) {
        (RecordView::Csv(record), Extract::Source(SourceKey::Position(index))) => {
            match record.get(*index) {
                Some(bytes) => RawField::Bytes(bytes),
                None => RawField::Missing,
            }
        }
        (RecordView::Json(value), Extract::Source(SourceKey::Name(path))) => {
            let mut current: &serde_json::Value = value;
            for part in path.split('.') {
                match current.get(part) {
                    Some(next) => current = next,
                    None => return RawField::Missing,
                }
            }
            RawField::Json(current)
        }
        _ => RawField::Missing,
    }
}

/// One source record: typed decode, constraint checks, ordering policy and a
/// direct append into the column builders. Rejected records never reach the
/// writer and are always counted with a diagnostic.
#[allow(clippy::too_many_arguments)]
fn process_record(
    plan: &CompiledPlan,
    view: RecordView<'_>,
    record_index: u64,
    row: &mut RowValues,
    writer: &mut CustomParquetWriter,
    recorder: &mut IntegrityRecorder,
    counters: &mut RunCounters,
    last_accepted: &mut Option<i64>,
) -> Result<()> {
    row.clear();
    let mut trace = IntegrityObservationTrace::default();
    trace.passed(IntegrityCategory::ParseFailure);

    let reject = |recorder: &mut IntegrityRecorder,
                  counters: &mut RunCounters,
                  trace: &IntegrityObservationTrace,
                  failed: Option<IntegrityCategory>,
                  timestamp: Option<i64>,
                  message: String| {
        counters.reject();
        let _ = recorder.observe(trace, failed, timestamp);
        let _ = recorder.diagnostic(
            failed.unwrap_or(IntegrityCategory::InvalidRecord),
            Some(record_index),
            message,
        );
    };

    // Event timestamp
    let timestamp = match decode_timestamp(
        &plan.event_timestamp,
        raw_field(&view, &plan.event_timestamp.extract),
        plan.trim,
        "event_timestamp_ns",
    ) {
        Ok(Some(value)) => value,
        Ok(None) => {
            reject(
                recorder,
                counters,
                &trace,
                Some(IntegrityCategory::InvalidRecord),
                None,
                "event_timestamp_ns: missing required timestamp".to_owned(),
            );
            return Ok(());
        }
        Err(error) => {
            reject(
                recorder,
                counters,
                &trace,
                Some(IntegrityCategory::InvalidRecord),
                None,
                error.message().to_owned(),
            );
            return Ok(());
        }
    };
    trace.event_timestamp_ns = Some(timestamp);

    // Chronological ordering policy (never fatal by itself; counted per record)
    if let Some(previous) = *last_accepted {
        let regressed = timestamp < previous;
        recorder.ordering(regressed, timestamp)?;
        if regressed {
            reject(
                recorder,
                counters,
                &trace,
                None,
                Some(timestamp),
                format!(
                    "event timestamp {timestamp} precedes the previously accepted timestamp {previous}"
                ),
            );
            return Ok(());
        }
    }

    let system_timestamp = match &plan.system_timestamp {
        Some(column) => {
            let raw = raw_field(&view, &column.extract);
            match decode_timestamp(column, raw, plan.trim, "system_timestamp_ns") {
                Ok(value) => value,
                Err(error) => {
                    reject(
                        recorder,
                        counters,
                        &trace,
                        Some(IntegrityCategory::InvalidRecord),
                        Some(timestamp),
                        error.message().to_owned(),
                    );
                    return Ok(());
                }
            }
        }
        None => None,
    };

    for (index, column) in plan.columns.iter().enumerate() {
        let value = match &column.extract {
            Extract::Constant(scalar) => Some(scalar.clone()),
            Extract::Unmapped => None,
            Extract::Source(_) => {
                let raw = raw_field(&view, &column.extract);
                match decode_payload(column, raw, plan.trim) {
                    Ok(value) => value,
                    Err(DecodeError::InvalidRecord(message)) => {
                        reject(
                            recorder,
                            counters,
                            &trace,
                            Some(IntegrityCategory::InvalidRecord),
                            Some(timestamp),
                            message,
                        );
                        return Ok(());
                    }
                    Err(DecodeError::TransformationFailure(message)) => {
                        // Record validation completed; the numerical
                        // transformation could not represent the value exactly.
                        trace.passed(IntegrityCategory::InvalidRecord);
                        reject(
                            recorder,
                            counters,
                            &trace,
                            Some(IntegrityCategory::TransformationFailure),
                            Some(timestamp),
                            message,
                        );
                        return Ok(());
                    }
                }
            }
        };
        row.payload[index] = value;
    }
    trace.passed(IntegrityCategory::InvalidRecord);
    trace.passed(IntegrityCategory::TransformationFailure);

    row.event_timestamp_ns = timestamp;
    row.system_timestamp_ns = system_timestamp;
    writer.write_row(row)?;
    recorder.observe(&trace, None, Some(timestamp))?;
    *last_accepted = Some(timestamp);
    counters.accept();
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn run_csv(
    plan: &mut CompiledPlan,
    reader: &mut CountingReader<'_>,
    writer: &mut CustomParquetWriter,
    recorder: &mut IntegrityRecorder,
    counters: &mut RunCounters,
    last_accepted: &mut Option<i64>,
) -> Result<()> {
    let header = plan.source.header.unwrap_or(true);
    let delimiter = plan
        .source
        .delimiter
        .as_deref()
        .and_then(|value| value.as_bytes().first().copied())
        .unwrap_or(b',');
    let mut reader = csv::ReaderBuilder::new()
        .has_headers(header)
        .delimiter(delimiter)
        .flexible(false)
        .from_reader(reader);
    if header {
        let headers = reader
            .byte_headers()
            .map_err(|error| invalid(format!("failed to read CSV header from source: {error}")))?;
        let mut names = Vec::with_capacity(headers.len());
        for field in headers.iter() {
            let name = std::str::from_utf8(field).map_err(|error| {
                invalid(format!("CSV header column is not valid UTF-8: {error}"))
            })?;
            names.push(name.to_owned());
        }
        plan.resolve_header(&names)?;
    } else {
        for column in &plan.columns {
            if let Extract::Source(SourceKey::Name(name)) = &column.extract {
                return Err(invalid(format!(
                    "mapping.{} refers to column {name:?} by name but source.header = false; use a positional mapping",
                    column.name
                )));
            }
        }
        if let Extract::Source(SourceKey::Name(_)) = &plan.event_timestamp.extract {
            return Err(invalid(
                "mapping.event_timestamp_ns refers to a column by name but source.header = false",
            ));
        }
    }
    let mut row = RowValues {
        payload: vec![None; plan.columns.len()],
        ..RowValues::default()
    };
    row.set_context(&plan.stream);
    let mut index: u64 = 0;
    for record in reader.byte_records() {
        index += 1;
        counters.records_read += 1;
        match record {
            Ok(record) => {
                process_record(
                    plan,
                    RecordView::Csv(&record),
                    index,
                    &mut row,
                    writer,
                    recorder,
                    counters,
                    last_accepted,
                )?;
            }
            Err(error) => {
                counters.reject();
                recorder.parse_failure(format!("invalid CSV record: {error}"))?;
            }
        }
    }
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn run_jsonl(
    plan: &CompiledPlan,
    reader: &mut CountingReader<'_>,
    writer: &mut CustomParquetWriter,
    recorder: &mut IntegrityRecorder,
    counters: &mut RunCounters,
    last_accepted: &mut Option<i64>,
) -> Result<()> {
    for column in &plan.columns {
        if let Extract::Source(SourceKey::Position(_index)) = &column.extract {
            return Err(invalid(format!(
                "mapping.{}: positional selection is not available for JSONL sources",
                column.name
            )));
        }
    }
    let mut decoder = JsonlDecoder::new(reader);
    let mut row = RowValues {
        payload: vec![None; plan.columns.len()],
        ..RowValues::default()
    };
    row.set_context(&plan.stream);
    let mut index: u64 = 0;
    loop {
        match decoder.next_json() {
            Ok(Some(value)) => {
                index += 1;
                counters.records_read += 1;
                process_record(
                    plan,
                    RecordView::Json(&value),
                    index,
                    &mut row,
                    writer,
                    recorder,
                    counters,
                    last_accepted,
                )?;
            }
            Ok(None) => break,
            Err(JsonlError::Record(error)) => {
                index += 1;
                counters.reject();
                recorder
                    .parse_failure(format!("malformed JSONL record: {error}"))
                    .map_err(|error| invalid(error.to_string()))?;
            }
            Err(JsonlError::Source(error)) => {
                return Err(FinThesisError::SourceRead {
                    path: plan.source.path.clone(),
                    source: error,
                });
            }
        }
    }
    Ok(())
}

fn violation_messages(evaluation: &serde_json::Value) -> String {
    evaluation["violations"]
        .as_array()
        .map(|violations| {
            violations
                .iter()
                .map(|violation| {
                    format!(
                        "{} ({})",
                        violation["message"].as_str().unwrap_or("policy violation"),
                        violation["threshold"].as_str().unwrap_or("unknown")
                    )
                })
                .collect::<Vec<_>>()
                .join("; ")
        })
        .unwrap_or_default()
}

fn build_manifest(
    plan: &CompiledPlan,
    files: &[WrittenFile],
    rows_written: u64,
    start_ns: Option<i64>,
    end_ns: Option<i64>,
    counters: &RunCounters,
    outcome: &crate::historical::normalize::custom::integrity::PolicyOutcome,
    observations: &serde_json::Value,
    started: Instant,
    input_sha256: String,
    input_size: u64,
) -> Result<CustomManifest> {
    if files.is_empty() || rows_written == 0 {
        return Err(invalid(
            "custom canonical publication produced no physical files",
        ));
    }
    let manifest_files: Vec<ManifestFile> = files
        .iter()
        .map(|file| ManifestFile {
            path: file.path.clone(),
            rows: file.rows,
            size_bytes: file.size_bytes,
            row_groups: file.row_groups,
            start_timestamp_ns: file.start_timestamp_ns,
            end_timestamp_ns: file.end_timestamp_ns,
            sha256: file.sha256.clone(),
        })
        .collect();
    let input = ManifestInput {
        path: plan.source.path.to_string_lossy().into_owned(),
        sha256: input_sha256,
        size_bytes: input_size,
        format: match plan.source.format {
            SourceFormat::Csv => "csv".to_owned(),
            SourceFormat::Jsonl => "jsonl".to_owned(),
        },
        container: container_code(plan.container()).to_owned(),
        member: plan.source.member.clone(),
    };
    let duration_ms = started.elapsed().as_millis() as u64;
    Ok(CustomManifest {
        protocol_version:
            crate::historical::normalize::custom::manifest::CUSTOM_MANIFEST_PROTOCOL_VERSION,
        schema_version: 1,
        job_id: plan.job_id,
        dataset_id: plan.dataset_id,
        content_type: crate::historical::normalize::custom::manifest::CUSTOM_CONTENT_TYPE
            .to_owned(),
        dataset_kind: crate::historical::normalize::custom::manifest::CUSTOM_MANIFEST_KIND
            .to_owned(),
        canonical_schema: ManifestSchema {
            id: plan.schema.id.clone(),
            version: plan.schema.version,
            fingerprint: plan.schema_fingerprint.clone(),
            document: plan.schema_pin.document.clone(),
        },
        normalization_profile: Some(ManifestProfile {
            id: plan.profile.id.clone(),
            fingerprint: plan.profile.fingerprint.clone(),
        }),
        instrument_namespace: plan.instrument_namespace.clone(),
        resolved_instruments: vec![json!({
            "instrument": {
                "instrument_id": plan.stream.instrument_id,
                "exchange": plan.stream.exchange,
                "symbol": plan.stream.symbol,
            }
        })],
        streams: vec![ManifestStream {
            stream_id: plan.stream.stream_id.clone(),
            directory: "data".to_owned(),
            sources: vec![ManifestSpan {
                task_id: 1,
                start_row: 0,
                end_row: rows_written,
            }],
            instrument: Some(json!({
                "exchange": plan.stream.exchange,
                "instrument_id": plan.stream.instrument_id,
                "symbol": plan.stream.symbol,
            })),
        }],
        source_tasks: vec![1],
        files: manifest_files,
        events_written: rows_written,
        files_written: files.len() as u64,
        start_timestamp_ns: start_ns,
        end_timestamp_ns: end_ns,
        input: Some(input),
        merge_inputs: Vec::new(),
        integrity_status: outcome.status.to_owned(),
        integrity_evaluation: outcome.evaluation.clone(),
        processing_metrics: json!({
            "records_read": counters.records_read,
            "accepted_records": counters.accepted_records,
            "rejected_records": counters.rejected_records,
            "observations": observations,
            "duration_ms": duration_ms,
            "schema_compiled": true,
        }),
    })
}

/// Execute one validated custom normalization job and return registration
/// evidence after the publication has been physically verified exactly once.
pub fn execute_custom_job(job: &CustomJob) -> Result<serde_json::Value> {
    let plan = CompiledPlan::compile(job)?;
    let staging = plan.output.staging_path.clone();
    let dataset = plan.output.dataset_path.clone();
    if staging.exists() || staging.is_symlink() {
        return Err(invalid(format!(
            "staging directory already exists: {}",
            staging.display()
        )));
    }
    if dataset.exists() || dataset.is_symlink() {
        return Err(invalid(format!(
            "dataset destination already exists: {}",
            dataset.display()
        )));
    }
    if staging.parent() != dataset.parent() {
        return Err(invalid(
            "output staging_path and dataset_path must share a parent directory for atomic publication",
        ));
    }
    if let Some(parent) = staging.parent() {
        fs::create_dir_all(parent).map_err(|error| {
            invalid(format!(
                "failed to create output parent {}: {error}",
                parent.display()
            ))
        })?;
    }
    fs::create_dir(&staging).map_err(|error| {
        invalid(format!(
            "failed to create staging directory {}: {error}",
            staging.display()
        ))
    })?;
    let started = Instant::now();

    // One streaming pass: records, observations, digests and physical files.
    let outcome = (|| -> Result<(CustomParquetWriter, IntegrityRecorder, RunCounters, String, u64)> {
        let mut recorder = IntegrityRecorder::new(
            &plan.source.path.to_string_lossy(),
            &plan.stream.stream_id,
        );
        let mut writer =
            CustomParquetWriter::new(&staging, &plan.schema, plan.parquet.clone())?;
        let mut header_resolved = plan.clone();
        let mut counters = RunCounters::default();
        let mut last_accepted: Option<i64> = None;
        let mut hasher = Sha256::new();
        let mut bytes: u64 = 0;
        with_validated_source_reader(
            &plan.source.path,
            plan.container(),
            plan.source.member.as_deref(),
            |reader| {
                let mut counting = CountingReader {
                    inner: reader,
                    hasher: &mut hasher,
                    bytes: &mut bytes,
                };
                match plan.source_format() {
                    SourceFormat::Csv => run_csv(
                        &mut header_resolved,
                        &mut counting,
                        &mut writer,
                        &mut recorder,
                        &mut counters,
                        &mut last_accepted,
                    ),
                    SourceFormat::Jsonl => run_jsonl(
                        &header_resolved,
                        &mut counting,
                        &mut writer,
                        &mut recorder,
                        &mut counters,
                        &mut last_accepted,
                    ),
                }
            },
        )?;
        let input_sha256 = hex_digest(&hasher);
        verify_input_pin(&plan, bytes, &input_sha256)?;
        writer.finish()?;
        Ok((writer, recorder, counters, input_sha256, bytes))
    })();
    let (writer, recorder, counters, input_sha256, input_size) = match outcome {
        Ok(value) => value,
        Err(error) => {
            let _ = fs::remove_dir_all(&staging);
            return Err(error);
        }
    };

    // Policy evaluation happens once, after all observations are recorded.
    let outcome = match recorder.evaluate(&plan.policy) {
        Ok(outcome) => outcome,
        Err(error) => {
            let _ = fs::remove_dir_all(&staging);
            return Err(error);
        }
    };
    if outcome.failed {
        let _ = fs::remove_dir_all(&staging);
        return Err(FinThesisError::RecordIntegrity {
            category: IntegrityCategory::InvalidRecord,
            message: format!(
                "custom canonical normalization violated the integrity policy: {}",
                violation_messages(&outcome.evaluation)
            ),
        });
    }
    if counters.records_read == 0 {
        let _ = fs::remove_dir_all(&staging);
        return Err(invalid(
            "custom canonical normalization read no physical records from the source",
        ));
    }
    if counters.accepted_records == 0 {
        let _ = fs::remove_dir_all(&staging);
        return Err(invalid(format!(
            "custom canonical normalization produced no accepted records ({} rejected; see diagnostics)",
            counters.rejected_records
        )));
    }

    let metrics = writer.metrics().clone();
    let files = writer.files().to_vec();
    let observations = serde_json::to_value(&recorder.metrics.global)
        .map_err(|error| invalid(format!("failed to encode integrity observations: {error}")))?;
    let manifest = match build_manifest(
        &plan,
        &files,
        metrics.rows_written,
        metrics.start_timestamp_ns,
        metrics.end_timestamp_ns,
        &counters,
        &outcome,
        &observations,
        started,
        input_sha256,
        input_size,
    ) {
        Ok(manifest) => manifest,
        Err(error) => {
            let _ = fs::remove_dir_all(&staging);
            return Err(error);
        }
    };
    if let Err(error) = write_manifest_and_publish(&staging, &dataset, &manifest) {
        let _ = fs::remove_dir_all(&staging);
        return Err(error);
    }
    // Exactly one independent verification pass produces the registration
    // evidence. Failures clean up the committed directory.
    match verify_custom_publication(&dataset) {
        Ok(evidence) => Ok(evidence),
        Err(error) => {
            let _ = fs::remove_dir_all(&dataset);
            Err(error)
        }
    }
}

/// Execute a job document and always return an authoritative response envelope.
pub fn execute_custom_job_response(job: &CustomJob) -> CustomJobResponse {
    match execute_custom_job(job) {
        Ok(evidence) => CustomJobResponse {
            schema_version: 1,
            kind: "canonical_custom_result".to_owned(),
            job_id: job.job_id,
            dataset_id: job.dataset_id,
            status: "complete".to_owned(),
            events_written: evidence["events_written"].as_u64().unwrap_or(0),
            files_written: evidence["files_written"].as_u64().unwrap_or(0),
            registration_evidence: Some(evidence),
            error: None,
        },
        Err(error) => CustomJobResponse {
            schema_version: 1,
            kind: "canonical_custom_result".to_owned(),
            job_id: job.job_id,
            dataset_id: job.dataset_id,
            status: "failed".to_owned(),
            events_written: 0,
            files_written: 0,
            registration_evidence: None,
            error: Some(CustomJobError {
                code: "execution_error".to_owned(),
                message: error.to_string(),
            }),
        },
    }
}
