//! Homogeneous chronological merge of compatible custom canonical
//! publications.
//!
//! Inputs must carry the identical canonical schema fingerprint and identical
//! physical Arrow layout. The merge streams every committed input file in
//! bounded batches, orders rows deterministically by
//! `(event_timestamp_ns, input ordinal, file order, row order)` and appends
//! into the same typed builders used by normalization, preserving exact
//! decimal representations and nullability. Each committed input is verified
//! independently (including its pinned manifest digest) before merging; the
//! output is published atomically and verified exactly once to produce
//! registration evidence.

use std::{collections::BTreeSet, fs, path::PathBuf, time::Instant};

use arrow_array::{Array, Int64Array, StringArray};
use parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder;
use serde::{Deserialize, Serialize};
use serde_json::json;

use crate::{
    historical::normalize::custom::{
        config::{CustomJobError, CustomJobResponse},
        manifest::{
            CUSTOM_CONTENT_TYPE, CUSTOM_MANIFEST_PROTOCOL_VERSION, CUSTOM_MERGE_KIND,
            CustomManifest, ManifestFile, ManifestMergeInput, ManifestSchema, ManifestSpan,
            ManifestStream, read_committed_manifest, sha256_bytes, write_manifest_and_publish,
        },
        verify::verify_custom_publication,
        writer::{CustomParquetWriter, RowValues},
    },
    shared::{
        canonical_schema::{CanonicalSchema, FieldKind, Scalar},
        error::{FinThesisError, Result},
        historical::{
            IntegrityAction, IntegrityPolicy, ResourceConfig, validate_integrity_policy,
            validate_resources,
        },
    },
};

fn invalid(message: impl Into<String>) -> FinThesisError {
    FinThesisError::InvalidConfiguration(message.into())
}

pub const CANONICAL_MERGE_PROTOCOL_VERSION: u32 = 1;
pub const CANONICAL_MERGE_KIND: &str = "canonical_custom_merge";
pub const MAX_MERGE_INPUTS: usize = 256;

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CanonicalMergeJob {
    pub protocol_version: u32,
    pub kind: String,
    pub job_id: u64,
    pub dataset_id: u64,
    #[serde(default)]
    pub instrument_namespace: Option<String>,
    pub canonical_schema: MergeSchemaPin,
    pub inputs: Vec<MergeInput>,
    pub output: MergeOutput,
    pub resources: ResourceConfig,
    /// Merge outputs enforce chronological consistency and count regressions
    /// under the timestamp_regression rule.
    #[serde(default = "default_policy")]
    pub integrity_policy: IntegrityPolicy,
}

fn default_policy() -> IntegrityPolicy {
    let rule = json!({
        "action": "fail",
        "max_count": 0,
        "max_rate": null,
        "minimum_samples": 0,
        "windows": {},
    });
    serde_json::from_value(json!({
        "enabled": true,
        "parse_failure": rule,
        "invalid_record": rule,
        "sequence_gap": rule,
        "timestamp_regression": rule,
        "missing_snapshot": rule,
        "invalid_book": rule,
        "transformation_failure": rule,
    }))
    .expect("default merge policy")
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct MergeSchemaPin {
    pub id: String,
    pub version: u32,
    pub fingerprint: String,
    pub document: serde_json::Value,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct MergeInput {
    /// Committed publication root directory.
    pub path: PathBuf,
    /// Pinned manifest digest of the committed publication.
    pub manifest_sha256: String,
    /// Optional registry dataset identifier echoed into evidence.
    #[serde(default)]
    pub dataset_id: Option<u64>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct MergeOutput {
    pub staging_path: PathBuf,
    pub dataset_path: PathBuf,
}

impl CanonicalMergeJob {
    pub fn parse_json(text: &str) -> Result<Self> {
        let job: Self = serde_json::from_str(text).map_err(|error| {
            invalid(format!("invalid custom canonical merge document: {error}"))
        })?;
        job.validate()?;
        Ok(job)
    }

    pub fn validate(&self) -> Result<()> {
        if self.protocol_version != CANONICAL_MERGE_PROTOCOL_VERSION {
            return Err(invalid(format!(
                "unsupported canonical merge protocol_version {}; expected {CANONICAL_MERGE_PROTOCOL_VERSION}",
                self.protocol_version
            )));
        }
        if self.kind != CANONICAL_MERGE_KIND {
            return Err(invalid(format!(
                "canonical merge kind must be {CANONICAL_MERGE_KIND:?}; found {:?}",
                self.kind
            )));
        }
        if self.job_id == 0 || self.dataset_id == 0 {
            return Err(invalid(
                "canonical merge requires positive job_id and dataset_id",
            ));
        }
        if self.inputs.is_empty() {
            return Err(invalid(
                "canonical merge requires at least one committed input publication",
            ));
        }
        if self.inputs.len() > MAX_MERGE_INPUTS {
            return Err(invalid(format!(
                "canonical merge supports at most {MAX_MERGE_INPUTS} input publications; found {}",
                self.inputs.len()
            )));
        }
        let unique = self
            .inputs
            .iter()
            .map(|input| input.path.clone())
            .collect::<BTreeSet<_>>();
        if unique.len() != self.inputs.len() {
            return Err(invalid(
                "each merge input publication may be selected only once",
            ));
        }
        for input in &self.inputs {
            if !input.path.is_absolute() {
                return Err(invalid(format!(
                    "merge input path must be absolute: {}",
                    input.path.display()
                )));
            }
            if !valid_digest(&input.manifest_sha256) {
                return Err(invalid(
                    "merge input manifest_sha256 must be a 64 character lowercase SHA-256 digest",
                ));
            }
        }
        if !self.output.staging_path.is_absolute() || !self.output.dataset_path.is_absolute() {
            return Err(invalid(
                "merge output staging and dataset paths must be absolute",
            ));
        }
        if self.output.staging_path == self.output.dataset_path {
            return Err(invalid(
                "merge output staging_path and dataset_path must be distinct",
            ));
        }
        if self.output.staging_path.parent() != self.output.dataset_path.parent() {
            return Err(invalid(
                "merge output staging_path and dataset_path must share a parent directory",
            ));
        }
        validate_resources(&self.resources)?;
        validate_integrity_policy(&self.integrity_policy)?;
        Ok(())
    }
}

fn valid_digest(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
}

/// Verified view of one committed input publication.
struct VerifiedInput {
    path: PathBuf,
    manifest_sha256: String,
    dataset_id: Option<u64>,
    schema: CanonicalSchema,
    files: Vec<(PathBuf, u64, Option<i64>, Option<i64>)>,
    streams: Vec<serde_json::Value>,
    events_written: u64,
}

/// Verify one committed input and bind it to its pinned manifest digest.
fn verify_input(input: &MergeInput) -> Result<VerifiedInput> {
    let (manifest, manifest_bytes, root) = read_committed_manifest(&input.path)?;
    let manifest_sha256 = sha256_bytes(&manifest_bytes);
    if manifest_sha256 != input.manifest_sha256 {
        return Err(invalid(format!(
            "merge input {} changed since preparation: expected manifest digest {} but verified {}",
            root.display(),
            input.manifest_sha256,
            manifest_sha256
        )));
    }
    let schema = CanonicalSchema::parse_json(
        &serde_json::to_string(&manifest.canonical_schema.document)
            .map_err(|error| invalid(error.to_string()))?,
    )
    .map_err(|error| invalid(format!("{error}")))?;
    if schema.id != manifest.canonical_schema.id
        || schema.version != manifest.canonical_schema.version
        || schema.fingerprint() != manifest.canonical_schema.fingerprint
    {
        return Err(invalid(format!(
            "merge input {} declares a schema identity that disagrees with its document",
            root.display()
        )));
    }
    if manifest.files.len() as u64 != manifest.files_written {
        return Err(invalid(format!(
            "merge input {} declares an inconsistent file inventory",
            root.display()
        )));
    }
    let mut files = Vec::with_capacity(manifest.files.len());
    for file in &manifest.files {
        let path = root.join(&file.path);
        if !path.is_file() || path.is_symlink() {
            return Err(invalid(format!(
                "merge input file is missing: {}",
                path.display()
            )));
        }
        files.push((
            path,
            file.rows,
            file.start_timestamp_ns,
            file.end_timestamp_ns,
        ));
    }
    Ok(VerifiedInput {
        path: root,
        manifest_sha256,
        dataset_id: input.dataset_id,
        schema,
        files,
        streams: manifest
            .streams
            .iter()
            .map(|stream| {
                json!({
                    "stream_id": stream.stream_id,
                    "instrument": stream.instrument,
                })
            })
            .collect(),
        events_written: manifest.events_written,
    })
}

/// Row source for one physical Parquet file.
struct FileCursor {
    reader: parquet::arrow::arrow_reader::ParquetRecordBatchReader,
    batch: Option<arrow_array::RecordBatch>,
    offset: usize,
}

impl FileCursor {
    fn open(path: &PathBuf) -> Result<Self> {
        let file = fs::File::open(path)
            .map_err(|error| invalid(format!("failed to open {}: {error}", path.display())))?;
        let builder = ParquetRecordBatchReaderBuilder::try_new(file)
            .map_err(|error| invalid(format!("failed to read {}: {error}", path.display())))?;
        let reader = builder
            .build()
            .map_err(|error| invalid(format!("failed to read {}: {error}", path.display())))?;
        Ok(Self {
            reader,
            batch: None,
            offset: 0,
        })
    }

    /// Advance to the next nonempty batch, if any.
    fn refill(&mut self) -> Result<()> {
        loop {
            match &self.batch {
                Some(batch) if self.offset < batch.num_rows() => return Ok(()),
                _ => {}
            }
            match self.reader.next().transpose().map_err(|error| {
                invalid(format!("failed to read canonical input batch: {error}"))
            })? {
                Some(batch) if batch.num_rows() > 0 => {
                    self.batch = Some(batch);
                    self.offset = 0;
                }
                Some(_) => continue,
                None => {
                    self.batch = None;
                    return Ok(());
                }
            }
        }
    }

    fn head_timestamp(&mut self) -> Result<Option<i64>> {
        self.refill()?;
        Ok(self.batch.as_ref().and_then(|batch| {
            batch
                .column(0)
                .as_any()
                .downcast_ref::<Int64Array>()
                .map(|column| column.value(self.offset))
        }))
    }

    fn take_row(&mut self, row: &mut RowValues, schema: &CanonicalSchema) -> Result<bool> {
        self.refill()?;
        let Some(batch) = self.batch.clone() else {
            return Ok(false);
        };
        let index = self.offset;
        row.clear();
        row.event_timestamp_ns = batch
            .column(0)
            .as_any()
            .downcast_ref::<Int64Array>()
            .ok_or_else(|| invalid("event_timestamp_ns is not Int64"))?
            .value(index);
        let system_column = batch
            .column(1)
            .as_any()
            .downcast_ref::<Int64Array>()
            .ok_or_else(|| invalid("system_timestamp_ns is not Int64"))?;
        row.system_timestamp_ns = if system_column.is_null(index) {
            None
        } else {
            Some(system_column.value(index))
        };
        for (position, name) in ["exchange", "instrument_id", "symbol", "stream_id"]
            .iter()
            .enumerate()
        {
            let column = batch.column(2 + position);
            if *name == "instrument_id" {
                row.instrument_id = column
                    .as_any()
                    .downcast_ref::<Int64Array>()
                    .ok_or_else(|| invalid("instrument_id is not Int64"))?
                    .value(index);
            } else {
                let text = column
                    .as_any()
                    .downcast_ref::<StringArray>()
                    .ok_or_else(|| invalid(format!("{name} is not Utf8")))?
                    .value(index);
                let target = match *name {
                    "exchange" => &mut row.exchange,
                    "symbol" => &mut row.symbol,
                    _ => &mut row.stream_id,
                };
                target.clear();
                target.push_str(text);
            }
        }
        for (field_index, field) in schema.fields.iter().enumerate() {
            let column = batch.column(6 + field_index);
            row.payload[field_index] = if column.is_null(index) {
                None
            } else {
                Some(read_scalar(
                    column,
                    index,
                    &field.kind,
                    &field.definition.name,
                )?)
            };
        }
        self.offset += 1;
        Ok(true)
    }
}

fn read_scalar(
    column: &std::sync::Arc<dyn Array>,
    index: usize,
    kind: &FieldKind,
    name: &str,
) -> Result<Scalar> {
    let any = column.as_any();
    let expected = |actual: &str| invalid(format!("{name}: unexpected physical type {actual}"));
    Ok(match kind {
        FieldKind::Boolean => Scalar::Boolean(
            any.downcast_ref::<arrow_array::BooleanArray>()
                .ok_or_else(|| expected("boolean"))?
                .value(index),
        ),
        FieldKind::Int8 => Scalar::Signed(i128::from(
            any.downcast_ref::<arrow_array::Int8Array>()
                .ok_or_else(|| expected("int8"))?
                .value(index),
        )),
        FieldKind::Int16 => Scalar::Signed(i128::from(
            any.downcast_ref::<arrow_array::Int16Array>()
                .ok_or_else(|| expected("int16"))?
                .value(index),
        )),
        FieldKind::Int32 => Scalar::Signed(i128::from(
            any.downcast_ref::<arrow_array::Int32Array>()
                .ok_or_else(|| expected("int32"))?
                .value(index),
        )),
        FieldKind::Int64 => Scalar::Signed(i128::from(
            any.downcast_ref::<arrow_array::Int64Array>()
                .ok_or_else(|| expected("int64"))?
                .value(index),
        )),
        FieldKind::UInt8 => Scalar::Unsigned(u128::from(
            any.downcast_ref::<arrow_array::UInt8Array>()
                .ok_or_else(|| expected("uint8"))?
                .value(index),
        )),
        FieldKind::UInt16 => Scalar::Unsigned(u128::from(
            any.downcast_ref::<arrow_array::UInt16Array>()
                .ok_or_else(|| expected("uint16"))?
                .value(index),
        )),
        FieldKind::UInt32 => Scalar::Unsigned(u128::from(
            any.downcast_ref::<arrow_array::UInt32Array>()
                .ok_or_else(|| expected("uint32"))?
                .value(index),
        )),
        FieldKind::UInt64 => Scalar::Unsigned(u128::from(
            any.downcast_ref::<arrow_array::UInt64Array>()
                .ok_or_else(|| expected("uint64"))?
                .value(index),
        )),
        FieldKind::Float32 => Scalar::Float(f64::from(
            any.downcast_ref::<arrow_array::Float32Array>()
                .ok_or_else(|| expected("float32"))?
                .value(index),
        )),
        FieldKind::Float64 => Scalar::Float(
            any.downcast_ref::<arrow_array::Float64Array>()
                .ok_or_else(|| expected("float64"))?
                .value(index),
        ),
        FieldKind::Decimal128 { .. } => Scalar::Decimal(arrow_buffer::i256::from_i128(
            any.downcast_ref::<arrow_array::Decimal128Array>()
                .ok_or_else(|| expected("decimal128"))?
                .value(index),
        )),
        FieldKind::Decimal256 { .. } => Scalar::Decimal(
            any.downcast_ref::<arrow_array::Decimal256Array>()
                .ok_or_else(|| expected("decimal256"))?
                .value(index),
        ),
        FieldKind::String | FieldKind::Enum { .. } => Scalar::Text(
            any.downcast_ref::<StringArray>()
                .ok_or_else(|| expected("utf8"))?
                .value(index)
                .to_owned(),
        ),
        FieldKind::Binary => Scalar::Binary(
            any.downcast_ref::<arrow_array::BinaryArray>()
                .ok_or_else(|| expected("binary"))?
                .value(index)
                .to_vec(),
        ),
        FieldKind::TimestampNs => Scalar::Timestamp(
            any.downcast_ref::<arrow_array::TimestampNanosecondArray>()
                .ok_or_else(|| expected("timestamp"))?
                .value(index),
        ),
    })
}

/// Pending head of one input file: smallest timestamp wins; ties break by
/// input ordinal and file order.
struct MergeHead {
    input_index: usize,
    file_index: usize,
    timestamp: i64,
}

/// Execute a homogeneous merge job and return registration evidence.
pub fn execute_canonical_merge(job: &CanonicalMergeJob) -> Result<serde_json::Value> {
    job.validate()?;
    let started = Instant::now();
    if job.output.staging_path.exists() || job.output.staging_path.is_symlink() {
        return Err(invalid(format!(
            "merge staging directory already exists: {}",
            job.output.staging_path.display()
        )));
    }
    if job.output.dataset_path.exists() || job.output.dataset_path.is_symlink() {
        return Err(invalid(format!(
            "merge dataset destination already exists: {}",
            job.output.dataset_path.display()
        )));
    }
    if let Some(parent) = job.output.staging_path.parent() {
        fs::create_dir_all(parent).map_err(|error| {
            invalid(format!(
                "failed to create merge output parent {}: {error}",
                parent.display()
            ))
        })?;
    }
    fs::create_dir(&job.output.staging_path).map_err(|error| {
        invalid(format!(
            "failed to create merge staging directory {}: {error}",
            job.output.staging_path.display()
        ))
    })?;

    // Independent verification of every committed input, bound to its pin.
    let verified: Vec<VerifiedInput> = job
        .inputs
        .iter()
        .map(verify_input)
        .collect::<Result<Vec<_>>>()?;
    let merged = merge_verified_inputs(job, &verified, started);
    match merged {
        Ok(evidence) => Ok(evidence),
        Err(error) => {
            let _ = fs::remove_dir_all(&job.output.staging_path);
            Err(error)
        }
    }
}

fn merge_verified_inputs(
    job: &CanonicalMergeJob,
    inputs: &[VerifiedInput],
    started: Instant,
) -> Result<serde_json::Value> {
    let schema = &inputs[0].schema;
    let fingerprint = schema.fingerprint();
    if inputs[0].schema.id != job.canonical_schema.id
        || inputs[0].schema.version != job.canonical_schema.version
        || fingerprint != job.canonical_schema.fingerprint
    {
        return Err(invalid(format!(
            "merge inputs declare canonical schema {} but the merge job pins {}@{} ({})",
            inputs[0].schema.reference(),
            job.canonical_schema.id,
            job.canonical_schema.version,
            job.canonical_schema.fingerprint
        )));
    }
    for input in inputs.iter().skip(1) {
        if input.schema.id != schema.id
            || input.schema.version != schema.version
            || input.schema.fingerprint() != fingerprint
        {
            return Err(invalid(format!(
                "merge input {} declares incompatible canonical schema {}; all inputs must share {}",
                input.path.display(),
                input.schema.reference(),
                schema.reference()
            )));
        }
    }

    let mut writer = CustomParquetWriter::new(
        &job.output.staging_path,
        schema,
        job.resources.parquet.clone(),
    )?;
    let mut cursors: Vec<Vec<FileCursor>> = Vec::with_capacity(inputs.len());
    for input in inputs {
        let mut files = Vec::with_capacity(input.files.len());
        for (path, _rows, _start, _end) in &input.files {
            files.push(FileCursor::open(path)?);
        }
        cursors.push(files);
    }

    let mut row = RowValues {
        payload: vec![None; schema.fields.len()],
        ..RowValues::default()
    };
    let mut total_rows: u64 = 0;
    let mut last_timestamp: Option<i64> = None;
    let mut regressions: u64 = 0;
    let mut per_input_rows = vec![0u64; inputs.len()];

    loop {
        let mut head: Option<MergeHead> = None;
        for (input_index, files) in cursors.iter_mut().enumerate() {
            for (file_index, cursor) in files.iter_mut().enumerate() {
                if let Some(timestamp) = cursor.head_timestamp()? {
                    let better = match &head {
                        None => true,
                        Some(current) => {
                            timestamp < current.timestamp
                                || (timestamp == current.timestamp
                                    && (input_index, file_index)
                                        < (current.input_index, current.file_index))
                        }
                    };
                    if better {
                        head = Some(MergeHead {
                            input_index,
                            file_index,
                            timestamp,
                        });
                    }
                }
            }
        }
        let Some(head) = head else { break };
        let input = &inputs[head.input_index];
        let cursor = &mut cursors[head.input_index][head.file_index];
        if !cursor.take_row(&mut row, schema)? {
            continue;
        }
        if let Some(previous) = last_timestamp
            && row.event_timestamp_ns < previous
        {
            regressions += 1;
            if job.integrity_policy.enabled
                && job.integrity_policy.timestamp_regression.action == IntegrityAction::Fail
            {
                return Err(FinThesisError::RecordIntegrity {
                    category: crate::shared::validation::IntegrityCategory::TimestampRegression,
                    message: format!(
                        "merge ordering regression at input {} file {}: timestamp {} precedes {previous}",
                        head.input_index, head.file_index, row.event_timestamp_ns
                    ),
                });
            }
        }
        writer.write_row(&row)?;
        last_timestamp = Some(row.event_timestamp_ns);
        total_rows += 1;
        per_input_rows[head.input_index] += 1;
        let _ = input;
    }
    writer.finish()?;
    let metrics = writer.metrics().clone();
    let files: Vec<ManifestFile> = writer
        .files()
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
    let merge_inputs: Vec<ManifestMergeInput> = inputs
        .iter()
        .enumerate()
        .map(|(index, input)| ManifestMergeInput {
            path: input.path.to_string_lossy().into_owned(),
            manifest_sha256: input.manifest_sha256.clone(),
            rows: per_input_rows[index],
            dataset_id: input.dataset_id,
            stream_id: input
                .streams
                .first()
                .and_then(|stream| stream["stream_id"].as_str())
                .unwrap_or_default()
                .to_owned(),
            instrument: input
                .streams
                .first()
                .and_then(|stream| stream.get("instrument").cloned())
                .unwrap_or_else(|| json!({})),
        })
        .collect();
    let streams = inputs
        .iter()
        .enumerate()
        .map(|(index, input)| {
            let stream_id = input
                .streams
                .first()
                .and_then(|stream| stream["stream_id"].as_str())
                .unwrap_or_default()
                .to_owned();
            ManifestStream {
                stream_id,
                directory: "data".to_owned(),
                sources: vec![ManifestSpan {
                    task_id: index as u64 + 1,
                    start_row: 0,
                    end_row: per_input_rows[index],
                }],
                instrument: input
                    .streams
                    .first()
                    .and_then(|stream| stream.get("instrument").cloned()),
            }
        })
        .collect();
    let duration_ms = started.elapsed().as_millis() as u64;
    let manifest = CustomManifest {
        protocol_version: CUSTOM_MANIFEST_PROTOCOL_VERSION,
        schema_version: 1,
        job_id: job.job_id,
        dataset_id: job.dataset_id,
        content_type: CUSTOM_CONTENT_TYPE.to_owned(),
        dataset_kind: CUSTOM_MERGE_KIND.to_owned(),
        canonical_schema: ManifestSchema {
            id: schema.id.clone(),
            version: schema.version,
            fingerprint: fingerprint.clone(),
            document: job.canonical_schema.document.clone(),
        },
        normalization_profile: None,
        instrument_namespace: job.instrument_namespace.clone(),
        resolved_instruments: inputs
            .iter()
            .filter_map(|input| {
                input
                    .streams
                    .first()
                    .and_then(|s| s.get("instrument").cloned())
            })
            .map(|instrument| json!({"instrument": instrument}))
            .collect(),
        streams,
        source_tasks: (0..inputs.len() as u64).map(|index| index + 1).collect(),
        files,
        events_written: total_rows,
        files_written: writer.files().len() as u64,
        start_timestamp_ns: metrics.start_timestamp_ns,
        end_timestamp_ns: metrics.end_timestamp_ns,
        input: None,
        merge_inputs,
        integrity_status: if regressions == 0 { "ok" } else { "degraded" }.to_owned(),
        integrity_evaluation: json!({
            "enabled": true,
            "status": if regressions == 0 { "ok" } else { "degraded" },
            "violations": if regressions == 0 {
                Vec::<serde_json::Value>::new()
            } else {
                vec![json!({
                    "category": "timestamp_regression",
                    "count": regressions,
                    "message": "merge inputs contain chronologically inconsistent rows; rows were merged in deterministic order",
                })]
            },
            "total_policy_violations": regressions,
        }),
        processing_metrics: json!({
            "inputs": inputs.len(),
            "input_rows": inputs.iter().map(|input| input.events_written).sum::<u64>(),
            "merged_rows": total_rows,
            "per_input_rows": per_input_rows,
            "ordering_regressions": regressions,
            "duration_ms": duration_ms,
        }),
    };
    write_manifest_and_publish(
        &job.output.staging_path,
        &job.output.dataset_path,
        &manifest,
    )?;
    // Exactly one independent verification of the merged publication.
    match verify_custom_publication(&job.output.dataset_path) {
        Ok(evidence) => Ok(evidence),
        Err(error) => {
            let _ = fs::remove_dir_all(&job.output.dataset_path);
            Err(error)
        }
    }
}

/// Execute a merge document and always return an authoritative envelope.
pub fn execute_canonical_merge_response(job: &CanonicalMergeJob) -> CustomJobResponse {
    match execute_canonical_merge(job) {
        Ok(evidence) => CustomJobResponse {
            schema_version: 1,
            kind: "canonical_custom_merge_result".to_owned(),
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
            kind: "canonical_custom_merge_result".to_owned(),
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

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MergeSummary {
    pub merged_rows: u64,
}
