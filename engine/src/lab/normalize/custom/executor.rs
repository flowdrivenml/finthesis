//! Execution, atomic publication and physical verification for user-defined
//! canonical schema normalization jobs.

use std::{
    fs,
    io::Read,
    path::{Path, PathBuf},
    time::{Instant, SystemTime, UNIX_EPOCH},
};

use arrow_schema::SchemaRef;
use serde::{Deserialize, Serialize};
use serde_json::json;

use crate::{
    historical::normalize::{
        custom::{
            config::{CustomJob, CustomJobError, CustomJobResponse, SourceFormat, StreamContext},
            decode::{DecodeError, RawField, decode_payload, decode_timestamp},
            plan::{CompiledPlan, Extract, SourceKey},
            writer::{CustomParquetWriter, RowValues, WrittenFile},
        },
        manifest::file_sha256,
    },
    shared::{
        canonical_schema::CanonicalSchema,
        error::{FinThesisError, Result},
        historical::{IntegrityAction, IntegrityPolicy, IntegrityRule},
        io::source::{JsonlDecoder, JsonlError, with_validated_source_reader},
    },
};

const MAX_DIAGNOSTICS: usize = 20;

fn invalid(message: impl Into<String>) -> FinThesisError {
    FinThesisError::InvalidConfiguration(message.into())
}

// -----------------------------------------------------------------------------
// Manifest and evidence documents
// -----------------------------------------------------------------------------

pub const CUSTOM_MANIFEST_PROTOCOL_VERSION: u32 = 5;
pub const CUSTOM_MANIFEST_KIND: &str = "canonical_custom";
pub const CUSTOM_CONTENT_TYPE: &str = "custom";

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ManifestSchema {
    pub id: String,
    pub version: u32,
    pub fingerprint: String,
    pub document: serde_json::Value,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ManifestProfile {
    pub id: String,
    pub fingerprint: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ManifestSpan {
    pub task_id: u64,
    pub start_row: u64,
    pub end_row: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ManifestStream {
    pub stream_id: String,
    pub directory: String,
    pub sources: Vec<ManifestSpan>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ManifestFile {
    pub path: String,
    pub rows: u64,
    pub size_bytes: u64,
    pub row_groups: u64,
    pub start_timestamp_ns: Option<i64>,
    pub end_timestamp_ns: Option<i64>,
    pub sha256: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ManifestInput {
    pub path: String,
    pub sha256: String,
    pub size_bytes: u64,
    pub format: String,
    pub container: String,
    pub member: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CustomManifest {
    pub protocol_version: u32,
    pub schema_version: u32,
    pub job_id: u64,
    pub dataset_id: u64,
    pub content_type: String,
    pub dataset_kind: String,
    pub canonical_schema: ManifestSchema,
    pub normalization_profile: ManifestProfile,
    pub instrument_namespace: Option<String>,
    pub resolved_instruments: Vec<serde_json::Value>,
    pub streams: Vec<ManifestStream>,
    pub source_tasks: Vec<u64>,
    pub files: Vec<ManifestFile>,
    pub events_written: u64,
    pub files_written: u64,
    pub start_timestamp_ns: Option<i64>,
    pub end_timestamp_ns: Option<i64>,
    pub input: ManifestInput,
    pub integrity_status: String,
    pub integrity_evaluation: serde_json::Value,
    pub processing_metrics: serde_json::Value,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PublicationStream {
    pub exchange: String,
    pub instrument_id: i64,
    pub symbol: String,
    pub stream_id: String,
}

// -----------------------------------------------------------------------------
// Run accounting
// -----------------------------------------------------------------------------

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct RunCounters {
    pub records_read: u64,
    pub accepted_records: u64,
    pub rejected_records: u64,
    pub parse_failure: u64,
    pub invalid_record: u64,
    pub transformation_failure: u64,
    pub timestamp_regression: u64,
}

impl RunCounters {
    fn reject(&mut self) {
        self.rejected_records += 1;
    }

    fn count(&mut self, category: &str) {
        match category {
            "parse_failure" => self.parse_failure += 1,
            "invalid_record" => self.invalid_record += 1,
            "transformation_failure" => self.transformation_failure += 1,
            "timestamp_regression" => self.timestamp_regression += 1,
            _ => {}
        }
    }
}

struct RunState {
    counters: RunCounters,
    diagnostics: Vec<serde_json::Value>,
    last_timestamp_ns: Option<i64>,
    started: Instant,
}

impl RunState {
    fn new() -> Self {
        Self {
            counters: RunCounters::default(),
            diagnostics: Vec::new(),
            last_timestamp_ns: None,
            started: Instant::now(),
        }
    }

    fn diagnostic(&mut self, category: &str, record: u64, message: impl Into<String>) {
        if self.diagnostics.len() < MAX_DIAGNOSTICS {
            let mut message = message.into();
            if message.len() > 1024 {
                message.truncate(1024);
            }
            self.diagnostics.push(json!({
                "category": category,
                "source_record": record,
                "message": message,
            }));
        }
    }

    fn violation(&mut self, category: &str, record: u64, message: impl Into<String>) {
        self.counters.count(category);
        self.counters.reject();
        self.diagnostic(category, record, message);
    }
}

#[derive(Debug, Clone)]
struct IntegrityOutcome {
    status: &'static str,
    evaluation: serde_json::Value,
}

// -----------------------------------------------------------------------------
// Public entry points
// -----------------------------------------------------------------------------

/// Accepted rows, physical inventory, totals and timestamp bounds.
type RunOutcome = (RunState, Vec<WrittenFile>, u64, Option<i64>, Option<i64>);

/// Execute one validated custom normalization job and return registration
/// evidence after the publication has been physically verified.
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
    let input = authenticate_input(&plan.source.path)?;
    fs::create_dir(&staging).map_err(|error| {
        invalid(format!(
            "failed to create staging directory {}: {error}",
            staging.display()
        ))
    })?;
    let outcome = (|| -> Result<RunOutcome> {
        let mut state = RunState::new();
        let mut writer =
            CustomParquetWriter::new(&staging, &plan.schema, &plan.stream, plan.parquet.clone())?;
        let mut header_resolved = plan.clone();
        with_validated_source_reader(
            &plan.source.path,
            plan.container(),
            plan.source.member.as_deref(),
            |reader| match plan.source_format() {
                SourceFormat::Csv => run_csv(&mut header_resolved, reader, &mut writer, &mut state),
                SourceFormat::Jsonl => run_jsonl(&header_resolved, reader, &mut writer, &mut state),
            },
        )?;
        writer.finish()?;
        let metrics = writer.metrics().clone();
        Ok((
            state,
            writer.files().to_vec(),
            metrics.rows_written,
            metrics.start_timestamp_ns,
            metrics.end_timestamp_ns,
        ))
    })();
    let (state, files, rows_written, start_ns, end_ns) = match outcome {
        Ok(value) => value,
        Err(error) => {
            let _ = fs::remove_dir_all(&staging);
            return Err(error);
        }
    };
    let integrity = match evaluate_integrity(&plan.policy, &state) {
        Ok(outcome) => outcome,
        Err(error) => {
            let _ = fs::remove_dir_all(&staging);
            return Err(error);
        }
    };
    if state.counters.records_read == 0 {
        let _ = fs::remove_dir_all(&staging);
        return Err(invalid(
            "custom canonical normalization read no physical records from the source",
        ));
    }
    if state.counters.accepted_records == 0 {
        let _ = fs::remove_dir_all(&staging);
        return Err(invalid(format!(
            "custom canonical normalization produced no accepted records ({} rejected; see diagnostics)",
            state.counters.rejected_records
        )));
    }
    let manifest = build_manifest(RunStats {
        plan: &plan,
        input: &input,
        files: &files,
        rows_written,
        start_ns,
        end_ns,
        state: &state,
        integrity: &integrity,
    })?;
    if let Err(error) = write_manifest_and_publish(&staging, &dataset, &manifest) {
        let _ = fs::remove_dir_all(&staging);
        return Err(error);
    }
    if let Err(error) = verify_custom_publication(&dataset) {
        let _ = fs::remove_dir_all(&dataset);
        return Err(error);
    }
    // The verified evidence is deterministic; re-derive it for the caller.
    verify_custom_publication(&dataset)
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

// -----------------------------------------------------------------------------
// Input authentication
// -----------------------------------------------------------------------------

fn authenticate_input(path: &Path) -> Result<ManifestInput> {
    let metadata = fs::metadata(path).map_err(|error| FinThesisError::SourceOpen {
        path: path.to_path_buf(),
        source: error,
    })?;
    if !metadata.is_file() {
        return Err(invalid(format!(
            "input is not a regular file: {}",
            path.display()
        )));
    }
    let sha256 = file_sha256(path).map_err(|error| FinThesisError::SourceRead {
        path: path.to_path_buf(),
        source: error,
    })?;
    Ok(ManifestInput {
        path: path.to_string_lossy().into_owned(),
        sha256,
        size_bytes: metadata.len(),
        format: String::new(),
        container: String::new(),
        member: None,
    })
}

// -----------------------------------------------------------------------------
// Record execution
// -----------------------------------------------------------------------------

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

fn process_record(
    plan: &CompiledPlan,
    view: RecordView<'_>,
    record_index: u64,
    row: &mut RowValues,
    writer: &mut CustomParquetWriter,
    state: &mut RunState,
) -> Result<()> {
    row.clear();
    // Event timestamp
    let timestamp_raw = raw_field(&view, &plan.event_timestamp.extract);
    let timestamp = match decode_timestamp(
        &plan.event_timestamp,
        timestamp_raw,
        plan.trim,
        "event_timestamp_ns",
    ) {
        Ok(Some(value)) => value,
        Ok(None) => {
            state.violation(
                "invalid_record",
                record_index,
                "event_timestamp_ns: missing required timestamp",
            );
            return Ok(());
        }
        Err(error) => {
            state.violation("invalid_record", record_index, error.message());
            return Ok(());
        }
    };
    if let Some(previous) = state.last_timestamp_ns
        && timestamp < previous
    {
        state.violation(
            "timestamp_regression",
            record_index,
            format!(
                "event timestamp {timestamp} precedes the previously accepted timestamp {previous}"
            ),
        );
        return Ok(());
    }
    let system_timestamp = match &plan.system_timestamp {
        Some(column) => {
            let raw = raw_field(&view, &column.extract);
            match decode_timestamp(column, raw, plan.trim, "system_timestamp_ns") {
                Ok(value) => value,
                Err(error) => {
                    state.violation("invalid_record", record_index, error.message());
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
                        state.violation("invalid_record", record_index, message);
                        return Ok(());
                    }
                    Err(DecodeError::TransformationFailure(message)) => {
                        state.violation("transformation_failure", record_index, message);
                        return Ok(());
                    }
                }
            }
        };
        row.payload[index] = value;
    }
    row.event_timestamp_ns = timestamp;
    row.system_timestamp_ns = system_timestamp;
    writer.write_row(row)?;
    state.last_timestamp_ns = Some(timestamp);
    state.counters.accepted_records += 1;
    Ok(())
}

fn run_csv(
    plan: &mut CompiledPlan,
    reader: &mut dyn Read,
    writer: &mut CustomParquetWriter,
    state: &mut RunState,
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
    let mut index: u64 = 0;
    for record in reader.byte_records() {
        index += 1;
        state.counters.records_read += 1;
        match record {
            Ok(record) => {
                process_record(
                    plan,
                    RecordView::Csv(&record),
                    index,
                    &mut row,
                    writer,
                    state,
                )?;
            }
            Err(error) => {
                state.violation(
                    "parse_failure",
                    index,
                    format!("invalid CSV record: {error}"),
                );
            }
        }
    }
    Ok(())
}

fn run_jsonl(
    plan: &CompiledPlan,
    reader: &mut dyn Read,
    writer: &mut CustomParquetWriter,
    state: &mut RunState,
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
    let mut index: u64 = 0;
    loop {
        match decoder.next_json() {
            Ok(Some(value)) => {
                index += 1;
                state.counters.records_read += 1;
                process_record(
                    plan,
                    RecordView::Json(&value),
                    index,
                    &mut row,
                    writer,
                    state,
                )?;
            }
            Ok(None) => break,
            Err(JsonlError::Record(error)) => {
                index += 1;
                state.counters.records_read += 1;
                state.violation(
                    "parse_failure",
                    index,
                    format!("malformed JSONL record: {error}"),
                );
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

// -----------------------------------------------------------------------------
// Integrity policy evaluation
// -----------------------------------------------------------------------------

fn evaluate_integrity(policy: &IntegrityPolicy, state: &RunState) -> Result<IntegrityOutcome> {
    if !policy.enabled {
        return Ok(IntegrityOutcome {
            status: "ok",
            evaluation: json!({
                "enabled": false,
                "status": "ok",
                "violations": [],
                "counters": state.counters,
            }),
        });
    }
    let total = state.counters.records_read;
    let rules: [(&str, u64, &IntegrityRule); 4] = [
        (
            "parse_failure",
            state.counters.parse_failure,
            &policy.parse_failure,
        ),
        (
            "invalid_record",
            state.counters.invalid_record,
            &policy.invalid_record,
        ),
        (
            "transformation_failure",
            state.counters.transformation_failure,
            &policy.transformation_failure,
        ),
        (
            "timestamp_regression",
            state.counters.timestamp_regression,
            &policy.timestamp_regression,
        ),
    ];
    let mut violations = Vec::new();
    let mut failed = false;
    let mut degraded = false;
    for (category, count, rule) in rules {
        if count == 0 {
            continue;
        }
        let count_exceeded = rule.max_count.is_some_and(|limit| count > limit);
        let rate_exceeded = rule
            .max_rate
            .filter(|_| total >= rule.minimum_samples.max(1))
            .is_some_and(|limit| (count as f64) / (total.max(1) as f64) > limit);
        if !count_exceeded && !rate_exceeded {
            continue;
        }
        violations.push(json!({
            "category": category,
            "count": count,
            "records": total,
            "action": match rule.action {
                IntegrityAction::Fail => "fail",
                IntegrityAction::Degrade => "degrade",
            },
            "max_count": rule.max_count,
            "max_rate": rule.max_rate,
            "reason": if count_exceeded { "max_count exceeded" } else { "max_rate exceeded" },
        }));
        match rule.action {
            IntegrityAction::Fail => failed = true,
            IntegrityAction::Degrade => degraded = true,
        }
    }
    let status = if degraded { "degraded" } else { "ok" };
    let evaluation = json!({
        "enabled": true,
        "status": status,
        "violations": violations,
        "counters": state.counters,
    });
    if failed {
        return Err(FinThesisError::RecordIntegrity {
            category: crate::shared::validation::IntegrityCategory::InvalidRecord,
            message: format!(
                "custom canonical normalization violated the integrity policy: {}",
                violations
                    .iter()
                    .map(|violation| format!(
                        "{} (count={}, records={}, {})",
                        violation["category"].as_str().unwrap_or("unknown"),
                        violation["count"],
                        violation["records"],
                        violation["reason"].as_str().unwrap_or("")
                    ))
                    .collect::<Vec<_>>()
                    .join("; ")
            ),
        });
    }
    Ok(IntegrityOutcome { status, evaluation })
}

// -----------------------------------------------------------------------------
// Manifest, staging and atomic publication
// -----------------------------------------------------------------------------

struct RunStats<'a> {
    plan: &'a CompiledPlan,
    input: &'a ManifestInput,
    files: &'a [WrittenFile],
    rows_written: u64,
    start_ns: Option<i64>,
    end_ns: Option<i64>,
    state: &'a RunState,
    integrity: &'a IntegrityOutcome,
}

fn build_manifest(stats: RunStats<'_>) -> Result<CustomManifest> {
    let (plan, input, files, rows_written, start_ns, end_ns, state, integrity) = (
        stats.plan,
        stats.input,
        stats.files,
        stats.rows_written,
        stats.start_ns,
        stats.end_ns,
        stats.state,
        stats.integrity,
    );
    if files.is_empty() || rows_written == 0 {
        return Err(invalid(
            "custom canonical publication produced no physical files",
        ));
    }
    let mut manifest_files = Vec::with_capacity(files.len());
    for file in files {
        let path = plan.output.staging_path.join(&file.path);
        let sha256 = file_sha256(&path).map_err(|error| FinThesisError::SourceRead {
            path: path.clone(),
            source: error,
        })?;
        manifest_files.push(ManifestFile {
            path: file.path.clone(),
            rows: file.rows,
            size_bytes: file.size_bytes,
            row_groups: file.row_groups,
            start_timestamp_ns: file.start_timestamp_ns,
            end_timestamp_ns: file.end_timestamp_ns,
            sha256,
        });
    }
    let mut input = input.clone();
    input.format = match plan.source.format {
        SourceFormat::Csv => "csv".to_owned(),
        SourceFormat::Jsonl => "jsonl".to_owned(),
    };
    input.container = match plan.container() {
        crate::shared::io::container::SourceContainer::Plain => "plain",
        crate::shared::io::container::SourceContainer::Gzip => "gzip",
        crate::shared::io::container::SourceContainer::Zip => "zip",
        crate::shared::io::container::SourceContainer::TarGzip => "tar_gzip",
    }
    .to_owned();
    input.member = plan.source.member.clone();
    let duration_ms = state.started.elapsed().as_millis() as u64;
    Ok(CustomManifest {
        protocol_version: CUSTOM_MANIFEST_PROTOCOL_VERSION,
        schema_version: 1,
        job_id: plan.job_id,
        dataset_id: plan.dataset_id,
        content_type: CUSTOM_CONTENT_TYPE.to_owned(),
        dataset_kind: CUSTOM_MANIFEST_KIND.to_owned(),
        canonical_schema: ManifestSchema {
            id: plan.schema.id.clone(),
            version: plan.schema.version,
            fingerprint: plan.schema_fingerprint.clone(),
            document: plan.schema_pin.document.clone(),
        },
        normalization_profile: ManifestProfile {
            id: plan.profile.id.clone(),
            fingerprint: plan.profile.fingerprint.clone(),
        },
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
        }],
        source_tasks: vec![1],
        files: manifest_files,
        events_written: rows_written,
        files_written: files.len() as u64,
        start_timestamp_ns: start_ns,
        end_timestamp_ns: end_ns,
        input,
        integrity_status: integrity.status.to_owned(),
        integrity_evaluation: integrity.evaluation.clone(),
        processing_metrics: json!({
            "records_read": state.counters.records_read,
            "accepted_records": state.counters.accepted_records,
            "rejected_records": state.counters.rejected_records,
            "parse_failure": state.counters.parse_failure,
            "invalid_record": state.counters.invalid_record,
            "transformation_failure": state.counters.transformation_failure,
            "timestamp_regression": state.counters.timestamp_regression,
            "duration_ms": duration_ms,
            "diagnostics": state.diagnostics,
            "schema_compiled": true,
        }),
    })
}

fn write_manifest_and_publish(
    staging: &Path,
    dataset: &Path,
    manifest: &CustomManifest,
) -> Result<()> {
    let manifest_path = staging.join("manifest.json");
    let bytes = serde_json::to_vec_pretty(manifest)
        .map_err(|error| invalid(format!("failed to serialize manifest: {error}")))?;
    fs::write(&manifest_path, &bytes)
        .map_err(|error| invalid(format!("failed to write manifest: {error}")))?;
    for entry in fs::read_dir(staging)
        .map_err(|error| invalid(format!("failed to inspect staging: {error}")))?
    {
        let entry =
            entry.map_err(|error| invalid(format!("failed to inspect staging: {error}")))?;
        sync_path(&entry.path())?;
    }
    sync_path(&manifest_path)?;
    sync_directory(staging)?;
    fs::rename(staging, dataset).map_err(|error| {
        invalid(format!(
            "failed to publish staging directory {} to {}: {error}",
            staging.display(),
            dataset.display()
        ))
    })?;
    if let Some(parent) = dataset.parent() {
        sync_directory(parent)?;
    }
    Ok(())
}

fn sync_path(path: &Path) -> Result<()> {
    if path.is_dir() {
        sync_directory(path)
    } else {
        let file = fs::File::open(path)
            .map_err(|error| invalid(format!("failed to open {}: {error}", path.display())))?;
        file.sync_all()
            .map_err(|error| invalid(format!("failed to sync {}: {error}", path.display())))
    }
}

fn sync_directory(path: &Path) -> Result<()> {
    let directory = fs::File::open(path)
        .map_err(|error| invalid(format!("failed to open {}: {error}", path.display())))?;
    directory
        .sync_all()
        .map_err(|error| invalid(format!("failed to sync {}: {error}", path.display())))
}

// -----------------------------------------------------------------------------
// Physical verification and registration evidence
// -----------------------------------------------------------------------------

/// Verify a committed custom canonical publication from its manifest and
/// physical files, returning authoritative registration evidence.
pub fn verify_custom_publication(root: &Path) -> Result<serde_json::Value> {
    if root.is_symlink() {
        return Err(invalid(format!(
            "publication root must not be a symlink: {}",
            root.display()
        )));
    }
    let root = root.canonicalize().map_err(|error| {
        invalid(format!(
            "publication root is unavailable {}: {error}",
            root.display()
        ))
    })?;
    let manifest_path = root.join("manifest.json");
    let manifest_bytes = fs::read(&manifest_path).map_err(|error| {
        invalid(format!(
            "publication manifest is unavailable {}: {error}",
            manifest_path.display()
        ))
    })?;
    let manifest: CustomManifest = serde_json::from_slice(&manifest_bytes)
        .map_err(|error| invalid(format!("invalid custom publication manifest: {error}")))?;
    verify_manifest_shape(&manifest)?;
    let schema = CanonicalSchema::parse_json(
        &serde_json::to_string(&manifest.canonical_schema.document)
            .map_err(|error| invalid(error.to_string()))?,
    )
    .map_err(|error| invalid(format!("{error}")))?;
    if schema.id != manifest.canonical_schema.id
        || schema.version != manifest.canonical_schema.version
        || schema.fingerprint() != manifest.canonical_schema.fingerprint
    {
        return Err(invalid(
            "manifest canonical schema identity or fingerprint disagrees with its document",
        ));
    }
    let expected_schema = schema.arrow_schema();
    if manifest.files.len() as u64 != manifest.files_written {
        return Err(invalid(
            "manifest files_written disagrees with its physical file inventory",
        ));
    }
    let mut verified_files = Vec::with_capacity(manifest.files.len());
    let mut rows_total: u64 = 0;
    let mut min_start: Option<i64> = None;
    let mut max_end: Option<i64> = None;
    for file in &manifest.files {
        let relative = Path::new(&file.path);
        if relative.is_absolute() || relative.components().any(|c| c.as_os_str() == "..") {
            return Err(invalid(format!(
                "manifest file path escapes the publication: {}",
                file.path
            )));
        }
        let path = root.join(relative);
        if !path.is_file() || path.is_symlink() {
            return Err(invalid(format!(
                "manifest file is missing or not a regular file: {}",
                path.display()
            )));
        }
        let metadata = fs::metadata(&path)
            .map_err(|error| invalid(format!("failed to inspect {}: {error}", path.display())))?;
        if metadata.len() != file.size_bytes {
            return Err(invalid(format!(
                "physical file size {} disagrees with the manifest size {}",
                metadata.len(),
                file.size_bytes
            )));
        }
        let sha256 = file_sha256(&path).map_err(|error| FinThesisError::SourceRead {
            path: path.clone(),
            source: error,
        })?;
        if sha256 != file.sha256 {
            return Err(invalid(format!(
                "physical file digest disagrees with the manifest for {}",
                file.path
            )));
        }
        let physical = inspect_parquet(&path, &expected_schema)?;
        if physical.rows != file.rows {
            return Err(invalid(format!(
                "parquet row count {} disagrees with the manifest rows {} for {}",
                physical.rows, file.rows, file.path
            )));
        }
        if physical.row_groups != file.row_groups {
            return Err(invalid(format!(
                "parquet row group count {} disagrees with the manifest for {}",
                physical.row_groups, file.path
            )));
        }
        if physical.start_timestamp_ns != file.start_timestamp_ns
            || physical.end_timestamp_ns != file.end_timestamp_ns
        {
            return Err(invalid(format!(
                "parquet timestamp bounds disagree with the manifest for {}",
                file.path
            )));
        }
        rows_total += physical.rows;
        if let Some(start) = file.start_timestamp_ns {
            min_start = Some(min_start.map_or(start, |current| current.min(start)));
        }
        if let Some(end) = file.end_timestamp_ns {
            max_end = Some(max_end.map_or(end, |current| current.max(end)));
        }
        verified_files.push(json!({
            "path": file.path,
            "sha256": sha256,
            "size_bytes": file.size_bytes,
            "rows": file.rows,
            "row_groups": file.row_groups,
            "start_timestamp_ns": file.start_timestamp_ns,
            "end_timestamp_ns": file.end_timestamp_ns,
        }));
    }
    if rows_total != manifest.events_written {
        return Err(invalid(format!(
            "physical row total {rows_total} disagrees with manifest events_written {}",
            manifest.events_written
        )));
    }
    if min_start != manifest.start_timestamp_ns || max_end != manifest.end_timestamp_ns {
        return Err(invalid(
            "publication timestamp bounds disagree with the manifest",
        ));
    }
    let manifest_sha256 = sha256_bytes(&manifest_bytes);
    let manifest_value = serde_json::to_value(&manifest)
        .map_err(|error| invalid(format!("failed to encode manifest evidence: {error}")))?;
    let created_at_ns = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_nanos() as i64)
        .unwrap_or(0);
    Ok(json!({
        "registration_version": 1,
        "schema_version": 1,
        "operation": "normalize_custom",
        "kind": "canonical_custom_publication",
        "verified": true,
        "path": root.to_string_lossy(),
        "manifest_path": manifest_path.to_string_lossy(),
        "manifest_sha256": manifest_sha256,
        "job_id": manifest.job_id,
        "dataset_id": manifest.dataset_id,
        "engine_dataset_id": manifest.dataset_id.to_string(),
        "instrument_namespace": manifest.instrument_namespace,
        "canonical_schema": manifest.canonical_schema,
        "normalization_profile": manifest.normalization_profile,
        "stream": PublicationStream {
            exchange: manifest.resolved_instruments.first()
                .and_then(|entry| entry["instrument"]["exchange"].as_str())
                .unwrap_or("")
                .to_owned(),
            instrument_id: manifest.resolved_instruments.first()
                .and_then(|entry| entry["instrument"]["instrument_id"].as_i64())
                .unwrap_or(0),
            symbol: manifest.resolved_instruments.first()
                .and_then(|entry| entry["instrument"]["symbol"].as_str())
                .unwrap_or("")
                .to_owned(),
            stream_id: manifest.streams.first()
                .map(|stream| stream.stream_id.clone())
                .unwrap_or_default(),
        },
        "input": manifest.input,
        "files": verified_files,
        "events_written": manifest.events_written,
        "files_written": manifest.files_written,
        "start_timestamp_ns": manifest.start_timestamp_ns,
        "end_timestamp_ns": manifest.end_timestamp_ns,
        "integrity_status": manifest.integrity_status,
        "integrity_evaluation": manifest.integrity_evaluation,
        "processing_metrics": manifest.processing_metrics,
        "manifest": manifest_value,
        "generated_at_ns": created_at_ns,
    }))
}

fn verify_manifest_shape(manifest: &CustomManifest) -> Result<()> {
    if manifest.protocol_version != CUSTOM_MANIFEST_PROTOCOL_VERSION {
        return Err(invalid(format!(
            "unsupported custom manifest protocol_version {}",
            manifest.protocol_version
        )));
    }
    if manifest.schema_version != 1 {
        return Err(invalid(format!(
            "unsupported custom manifest schema_version {}",
            manifest.schema_version
        )));
    }
    if manifest.content_type != CUSTOM_CONTENT_TYPE || manifest.dataset_kind != CUSTOM_MANIFEST_KIND
    {
        return Err(invalid(
            "manifest content_type or dataset_kind is not a custom canonical publication",
        ));
    }
    if manifest.files.is_empty() {
        return Err(invalid("manifest declares no physical files"));
    }
    Ok(())
}

struct PhysicalFile {
    rows: u64,
    row_groups: u64,
    start_timestamp_ns: Option<i64>,
    end_timestamp_ns: Option<i64>,
}

fn inspect_parquet(path: &Path, expected: &SchemaRef) -> Result<PhysicalFile> {
    use parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder;
    let file = fs::File::open(path)
        .map_err(|error| invalid(format!("failed to open {}: {error}", path.display())))?;
    let builder = ParquetRecordBatchReaderBuilder::try_new(file).map_err(|error| {
        invalid(format!(
            "failed to read Parquet metadata for {}: {error}",
            path.display()
        ))
    })?;
    let actual = builder.schema();
    if actual.fields().len() != expected.fields().len() {
        return Err(invalid(format!(
            "physical schema of {} has {} columns; expected {}",
            path.display(),
            actual.fields().len(),
            expected.fields().len()
        )));
    }
    for (left, right) in actual.fields().iter().zip(expected.fields().iter()) {
        if left.name() != right.name()
            || left.data_type() != right.data_type()
            || left.is_nullable() != right.is_nullable()
        {
            return Err(invalid(format!(
                "physical column '{}' of {} disagrees with the canonical schema (expected '{}' {:?}, found '{}' {:?})",
                left.name(),
                path.display(),
                right.name(),
                right.data_type(),
                left.name(),
                left.data_type()
            )));
        }
    }
    let metadata = builder.metadata().clone();
    let rows = metadata.file_metadata().num_rows() as u64;
    let row_groups = metadata.num_row_groups() as u64;
    let (start_timestamp_ns, end_timestamp_ns) = timestamp_bounds(path, &metadata, rows)?;
    Ok(PhysicalFile {
        rows,
        row_groups,
        start_timestamp_ns,
        end_timestamp_ns,
    })
}

fn timestamp_bounds(
    path: &Path,
    metadata: &parquet::file::metadata::ParquetMetaData,
    rows: u64,
) -> Result<(Option<i64>, Option<i64>)> {
    use parquet::file::statistics::Statistics;
    let mut minimum: Option<i64> = None;
    let mut maximum: Option<i64> = None;
    let mut complete = rows > 0;
    for group in metadata.row_groups() {
        let column = group.column(0);
        match column.statistics() {
            Some(Statistics::Int64(stats)) => {
                let lo = stats.min_opt().copied();
                let hi = stats.max_opt().copied();
                if let (Some(lo), Some(hi)) = (lo, hi) {
                    minimum = Some(minimum.map_or(lo, |current| current.min(lo)));
                    maximum = Some(maximum.map_or(hi, |current| current.max(hi)));
                    continue;
                }
                complete = false;
            }
            _ => complete = false,
        }
    }
    if complete {
        return Ok((minimum, maximum));
    }
    // Fall back to a single-column scan when statistics are unavailable.
    use arrow_array::Array;
    use arrow_array::Int64Array;
    use parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder;
    let file = fs::File::open(path)
        .map_err(|error| invalid(format!("failed to open {}: {error}", path.display())))?;
    let builder = ParquetRecordBatchReaderBuilder::try_new(file)
        .map_err(|error| invalid(format!("failed to read {}: {error}", path.display())))?;
    let reader = builder
        .build()
        .map_err(|error| invalid(format!("failed to read {}: {error}", path.display())))?;
    let mut minimum = None;
    let mut maximum = None;
    for batch in reader {
        let batch = batch
            .map_err(|error| invalid(format!("failed to read {}: {error}", path.display())))?;
        let column = batch
            .column(0)
            .as_any()
            .downcast_ref::<Int64Array>()
            .ok_or_else(|| {
                invalid(format!(
                    "event_timestamp_ns is not Int64 in {}",
                    path.display()
                ))
            })?;
        for index in 0..column.len() {
            if column.is_null(index) {
                continue;
            }
            let value = column.value(index);
            minimum = Some(minimum.map_or(value, |current: i64| current.min(value)));
            maximum = Some(maximum.map_or(value, |current: i64| current.max(value)));
        }
    }
    Ok((minimum, maximum))
}

fn sha256_bytes(bytes: &[u8]) -> String {
    use sha2::{Digest, Sha256};
    let digest = Sha256::digest(bytes);
    let mut text = String::with_capacity(digest.len() * 2);
    for byte in digest {
        text.push_str(&format!("{byte:02x}"));
    }
    text
}

/// Unused placeholder to keep the stream context type linked into evidence.
pub fn _stream_context(context: &StreamContext) -> PublicationStream {
    PublicationStream {
        exchange: context.exchange.clone(),
        instrument_id: context.instrument_id,
        symbol: context.symbol.clone(),
        stream_id: context.stream_id.clone(),
    }
}

/// Path helper used by callers to derive the canonical publication manifest path.
pub fn manifest_path(root: &Path) -> PathBuf {
    root.join("manifest.json")
}
