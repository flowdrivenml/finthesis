//! Homogeneous chronological merge of compatible custom canonical
//! publications.
//!
//! Inputs must carry the identical canonical schema fingerprint and physical
//! Arrow layout. Every committed input is verified once against its pinned
//! manifest digest and physical evidence (file sizes, content fingerprints,
//! physical schema, row counts and timestamp bounds) before any output is
//! written. Selection reuses the shared bounded k-way merge queue
//! (`HeadQueue`, O(log K) per observation), opens files lazily, bounds
//! concurrent open files and Arrow batches by the configured resource
//! budgets, and falls back to bounded fan-in multi-pass merging through
//! scratch Parquet runs when the inputs exceed one pass.
//!
//! Ordering contract: `(event_timestamp_ns, input ordinal, file order, row
//! order)`. Equal timestamps are ordered deterministically by the input
//! ordinal declared in the merge job and never imply real-world causality.
//! Every stream identity, instrument, recording and parent publication is
//! preserved through nested merges.

use std::{
    collections::{BTreeMap, BTreeSet, HashMap},
    fs::{self, File},
    path::{Path, PathBuf},
    sync::Arc,
    time::Instant,
};

use arrow_array::{
    Array, BinaryArray, Int64Array, RecordBatch, StringArray, UInt32Array, UInt64Array,
};
use arrow_schema::{DataType, Field, Schema, SchemaRef};
use parquet::{
    arrow::{ArrowWriter, arrow_reader::ParquetRecordBatchReaderBuilder},
    basic::{Compression, ZstdLevel},
    file::properties::WriterProperties,
};
use serde::Deserialize;
use serde_json::{Value, json};

use crate::{
    historical::normalize::custom::{
        config::{CustomJobError, CustomJobResponse},
        integrity::{IntegrityRecorder, violation_messages},
        manifest::{
            CUSTOM_CONTENT_TYPE, CUSTOM_MANIFEST_PROTOCOL_VERSION, CUSTOM_MERGE_KIND,
            CustomManifest, ManifestFile, ManifestInput, ManifestMergeInput, ManifestMergeStream,
            ManifestSchema, ManifestSourcePublication, ManifestSpan, ManifestStream,
            OwnedDirectory, write_manifest_and_publish,
        },
        verify::{VerifiedFile, verify_committed_publication_pinned, verify_custom_publication},
        writer::{BatchBuilder, CustomParquetWriter, RowValues},
    },
    shared::{
        canonical_schema::{CanonicalSchema, FieldKind, Scalar},
        error::{FinThesisError, Result},
        historical::{
            IntegrityPolicy, ResourceConfig, validate_integrity_policy, validate_resources,
        },
        merge::{HeadQueue, MergeError, MergeKey, MergePoll},
    },
};

fn invalid(message: impl Into<String>) -> FinThesisError {
    FinThesisError::InvalidConfiguration(message.into())
}

pub const CANONICAL_MERGE_PROTOCOL_VERSION: u32 = 1;
pub const CANONICAL_MERGE_KIND: &str = "canonical_custom_merge";
pub const MAX_MERGE_INPUTS: usize = 256;
/// Internal column written only in scratch merge runs to carry the original
/// input ordinal through multi-pass merges. It can never collide with a user
/// field because schema identifiers must start with a lowercase letter.
const RUN_PROVENANCE_COLUMN: &str = "__canonical_merge_source";
const MAX_BATCH_ROWS: usize = 65_536;
const SOURCE_READER_OVERHEAD_BYTES: u64 = 64 * 1024;
const OUTPUT_FILE_ALLOWANCE: usize = 2;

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
    /// Merge-level chronological observations are evaluated with the shared
    /// integrity policy evaluator; upstream degraded inputs always propagate.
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
    pub document: Value,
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

// -----------------------------------------------------------------------------
// Verified inputs
// -----------------------------------------------------------------------------

#[derive(Debug, Clone)]
struct InputStream {
    stream_id: String,
    exchange: String,
    instrument_id: i64,
    symbol: String,
    rows: u64,
    instrument: Value,
}

#[derive(Debug)]
struct VerifiedInput {
    root: PathBuf,
    manifest_sha256: String,
    dataset_id: Option<u64>,
    schema: CanonicalSchema,
    files: Vec<VerifiedFile>,
    streams: Vec<InputStream>,
    events_written: u64,
    recordings: Vec<ManifestInput>,
    source_publications: Vec<ManifestSourcePublication>,
    integrity_status: String,
}

/// Verify one committed input once: pinned manifest digest, schema identity
/// and fingerprint, physical files (size, digest, schema, row counts, row
/// groups, timestamp bounds, chronological file order) and lineage metadata.
fn verify_input(input: &MergeInput) -> Result<VerifiedInput> {
    let verified = verify_committed_publication_pinned(&input.path, Some(&input.manifest_sha256))?;
    let manifest = &verified.manifest;
    if manifest.streams.is_empty() {
        return Err(invalid(format!(
            "merge input {} declares no streams",
            verified.root.display()
        )));
    }
    let mut streams = Vec::with_capacity(manifest.streams.len());
    for stream in &manifest.streams {
        let rows = match stream.rows {
            Some(rows) => rows,
            // Older single-stream publications predate per-stream row accounting.
            None if manifest.streams.len() == 1 => manifest.events_written,
            None => {
                return Err(invalid(format!(
                    "merge input {} stream {} has no declared row count in a multi-stream publication",
                    verified.root.display(),
                    stream.stream_id
                )));
            }
        };
        let instrument = stream.instrument.clone().ok_or_else(|| {
            invalid(format!(
                "merge input {} stream {} has no instrument identity",
                verified.root.display(),
                stream.stream_id
            ))
        })?;
        let exchange = instrument["exchange"]
            .as_str()
            .unwrap_or_default()
            .to_owned();
        let symbol = instrument["symbol"].as_str().unwrap_or_default().to_owned();
        let instrument_id = instrument["instrument_id"].as_i64().unwrap_or(0);
        if exchange.is_empty() || symbol.is_empty() || instrument_id <= 0 {
            return Err(invalid(format!(
                "merge input {} stream {} has an incomplete instrument identity",
                verified.root.display(),
                stream.stream_id
            )));
        }
        streams.push(InputStream {
            stream_id: stream.stream_id.clone(),
            exchange,
            instrument_id,
            symbol,
            rows,
            instrument,
        });
    }
    // Original recordings and upstream publication identities across nested merges.
    let mut recordings: Vec<ManifestInput> = Vec::new();
    let mut push_recording = |recording: &ManifestInput| {
        let duplicate = recordings.iter().any(|existing| {
            existing.path == recording.path
                && existing.sha256 == recording.sha256
                && existing.format == recording.format
                && existing.container == recording.container
                && existing.member == recording.member
        });
        if !duplicate {
            recordings.push(recording.clone());
        }
    };
    if let Some(recording) = &manifest.input {
        push_recording(recording);
    }
    let mut source_publications: Vec<ManifestSourcePublication> = Vec::new();
    let mut push_source = |source: &ManifestSourcePublication| {
        if !source_publications.iter().any(|existing| {
            existing.path == source.path && existing.manifest_sha256 == source.manifest_sha256
        }) {
            source_publications.push(source.clone());
        }
    };
    for upstream in &manifest.merge_inputs {
        for recording in &upstream.recordings {
            push_recording(recording);
        }
        push_source(&ManifestSourcePublication {
            path: upstream.path.clone(),
            manifest_sha256: upstream.manifest_sha256.clone(),
            dataset_id: upstream.dataset_id,
        });
        for ancestor in &upstream.source_publications {
            push_source(ancestor);
        }
    }
    Ok(VerifiedInput {
        root: verified.root.clone(),
        manifest_sha256: verified.manifest_sha256.clone(),
        dataset_id: input.dataset_id,
        schema: verified.schema,
        files: verified.files,
        streams,
        events_written: manifest.events_written,
        recordings,
        source_publications,
        integrity_status: manifest.integrity_status.clone(),
    })
}

// -----------------------------------------------------------------------------
// Resource planning
// -----------------------------------------------------------------------------

#[derive(Debug, Clone, Copy)]
struct MergePlan {
    fan_in: usize,
    batch_rows: usize,
}

fn estimated_row_bytes(schema: &CanonicalSchema) -> u64 {
    let mut bytes: u64 = 8 + 8 + 32 + 32 + 32;
    for field in &schema.fields {
        bytes = bytes.saturating_add(match field.kind {
            FieldKind::Boolean | FieldKind::Int8 | FieldKind::UInt8 => 1,
            FieldKind::Int16 | FieldKind::UInt16 => 2,
            FieldKind::Int32 | FieldKind::UInt32 | FieldKind::Float32 => 4,
            FieldKind::Int64 | FieldKind::UInt64 | FieldKind::Float64 | FieldKind::TimestampNs => 8,
            FieldKind::Decimal128 { .. } => 16,
            FieldKind::Decimal256 { .. } => 32,
            FieldKind::String | FieldKind::Enum { .. } | FieldKind::Binary => 64,
        });
    }
    bytes.max(64)
}

/// Derive bounded fan-in and batch size from the configured file-descriptor
/// and memory budgets. Rejects operations that cannot run within budget.
fn plan_merge(
    job: &CanonicalMergeJob,
    schema: &CanonicalSchema,
    inputs: usize,
) -> Result<MergePlan> {
    let open_files = usize::try_from(job.resources.normalization_limits.open_files)
        .map_err(|_| invalid("normalization_limits.open_files does not fit this platform"))?;
    if open_files <= OUTPUT_FILE_ALLOWANCE {
        return Err(invalid(format!(
            "canonical merge requires normalization_limits.open_files to be at least {}; configured {}",
            OUTPUT_FILE_ALLOWANCE + 1,
            open_files
        )));
    }
    let max_by_files = open_files - OUTPUT_FILE_ALLOWANCE;
    let row_bytes = estimated_row_bytes(schema);
    let row_group_target = job.resources.parquet.row_group_target_bytes;
    let memory = job.resources.memory_budget_bytes;
    let available = memory.checked_sub(row_group_target).ok_or_else(|| {
        invalid(format!(
            "canonical merge memory_budget_bytes ({memory}) must exceed parquet.row_group_target_bytes ({row_group_target}) to buffer output row groups"
        ))
    })?;
    let per_source_floor = SOURCE_READER_OVERHEAD_BYTES.saturating_add(row_bytes);
    let max_by_memory = usize::try_from(available / per_source_floor).unwrap_or(usize::MAX);
    if max_by_memory == 0 {
        return Err(invalid(format!(
            "canonical merge memory_budget_bytes ({memory}) cannot hold one buffered input batch plus the output row group; increase memory_budget_bytes or lower parquet.row_group_target_bytes"
        )));
    }
    let fan_in = inputs.min(max_by_files).min(max_by_memory).max(1);
    if inputs > 1 && fan_in < 2 {
        return Err(invalid(format!(
            "canonical merge of {inputs} inputs requires at least two concurrent input streams; normalization_limits.open_files permits {max_by_files} and memory_budget_bytes permits {max_by_memory}"
        )));
    }
    let per_source = available / fan_in as u64;
    let batch_bytes = per_source.saturating_sub(SOURCE_READER_OVERHEAD_BYTES);
    if batch_bytes < row_bytes {
        return Err(invalid(format!(
            "canonical merge memory budget leaves no room for an input batch ({per_source} bytes per stream, {row_bytes} bytes per row); increase memory_budget_bytes"
        )));
    }
    let batch_rows = usize::try_from(batch_bytes / row_bytes)
        .unwrap_or(MAX_BATCH_ROWS)
        .clamp(1, MAX_BATCH_ROWS);
    Ok(MergePlan { fan_in, batch_rows })
}

// -----------------------------------------------------------------------------
// Streaming cursor and bounded k-way selection
// -----------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Provenance {
    Fixed(u32),
    Column,
}

#[derive(Debug, Clone)]
struct PassSource {
    files: Vec<PathBuf>,
    provenance: Provenance,
}

#[derive(Debug, Clone, Copy)]
struct Head {
    timestamp: i64,
    provenance: u32,
    file_index: u64,
    row_index: u64,
}

/// Sequential cursor over the chronologically ordered files of one logical
/// input stream. Files are opened lazily and released as soon as exhausted,
/// so one active cursor holds one file descriptor and one Arrow batch.
struct Cursor {
    files: Vec<PathBuf>,
    next_file: usize,
    reader: Option<parquet::arrow::arrow_reader::ParquetRecordBatchReader>,
    batch: Option<RecordBatch>,
    offset: usize,
    batch_rows: usize,
    canonical_schema: SchemaRef,
    canonical_columns: usize,
    provenance: Provenance,
    has_provenance_column: bool,
    fixed_provenance: u32,
    current_file_index: u64,
    current_row_index: u64,
    head: Option<Head>,
    label: String,
}

impl Cursor {
    fn new(
        source: &PassSource,
        index: usize,
        batch_rows: usize,
        schema: &CanonicalSchema,
    ) -> Result<Self> {
        Ok(Self {
            files: source.files.clone(),
            next_file: 0,
            reader: None,
            batch: None,
            offset: 0,
            batch_rows,
            canonical_schema: schema.arrow_schema(),
            canonical_columns: schema.fields.len() + 6,
            provenance: source.provenance,
            has_provenance_column: false,
            fixed_provenance: match source.provenance {
                Provenance::Fixed(ordinal) => ordinal,
                Provenance::Column => 0,
            },
            current_file_index: 0,
            current_row_index: 0,
            head: None,
            label: format!("merge stream {index}"),
        })
    }

    fn ensure_head(&mut self) -> Result<Option<Head>> {
        if self.head.is_some() {
            return Ok(self.head);
        }
        loop {
            if let Some(batch) = &self.batch
                && self.offset < batch.num_rows()
            {
                let timestamp = batch
                    .column(0)
                    .as_any()
                    .downcast_ref::<Int64Array>()
                    .ok_or_else(|| {
                        invalid(format!("{}: event_timestamp_ns is not Int64", self.label))
                    })?
                    .value(self.offset);
                let provenance = if self.has_provenance_column {
                    batch
                        .column(self.canonical_columns)
                        .as_any()
                        .downcast_ref::<UInt32Array>()
                        .ok_or_else(|| {
                            invalid(format!(
                                "{}: merge provenance column is not UInt32",
                                self.label
                            ))
                        })?
                        .value(self.offset)
                } else {
                    self.fixed_provenance
                };
                let head = Head {
                    timestamp,
                    provenance,
                    file_index: self.current_file_index,
                    row_index: self.current_row_index,
                };
                self.head = Some(head);
                return Ok(Some(head));
            }
            self.load_next_batch()?;
            if self.batch.is_none() {
                return Ok(None);
            }
        }
    }

    fn load_next_batch(&mut self) -> Result<()> {
        loop {
            if self.reader.is_none() {
                if self.next_file >= self.files.len() {
                    self.batch = None;
                    return Ok(());
                }
                let path = self.files[self.next_file].clone();
                let file = File::open(&path).map_err(|error| {
                    invalid(format!("failed to open {}: {error}", path.display()))
                })?;
                let builder = ParquetRecordBatchReaderBuilder::try_new(file).map_err(|error| {
                    invalid(format!(
                        "failed to read Parquet metadata for {}: {error}",
                        path.display()
                    ))
                })?;
                let builder = builder.with_batch_size(self.batch_rows);
                let actual = builder.schema();
                let has_provenance = actual.fields().len() == self.canonical_columns + 1
                    && actual.field(self.canonical_columns).name() == RUN_PROVENANCE_COLUMN;
                if actual.fields().len() != self.canonical_columns && !has_provenance {
                    return Err(invalid(format!(
                        "{}: physical schema of {} has {} columns; expected {}",
                        self.label,
                        path.display(),
                        actual.fields().len(),
                        self.canonical_columns
                    )));
                }
                for (left, right) in actual
                    .fields()
                    .iter()
                    .take(self.canonical_columns)
                    .zip(self.canonical_schema.fields().iter())
                {
                    if left.name() != right.name()
                        || left.data_type() != right.data_type()
                        || left.is_nullable() != right.is_nullable()
                    {
                        return Err(invalid(format!(
                            "{}: physical column '{}' of {} disagrees with the canonical schema",
                            self.label,
                            left.name(),
                            path.display()
                        )));
                    }
                }
                if has_provenance {
                    let field = actual.field(self.canonical_columns);
                    if field.data_type() != &DataType::UInt32 || field.is_nullable() {
                        return Err(invalid(format!(
                            "{}: scratch merge run {} has an invalid provenance column",
                            self.label,
                            path.display()
                        )));
                    }
                }
                if matches!(self.provenance, Provenance::Column) && !has_provenance {
                    return Err(invalid(format!(
                        "{}: scratch merge run {} lacks its provenance column",
                        self.label,
                        path.display()
                    )));
                }
                self.has_provenance_column = has_provenance;
                self.current_file_index = self.next_file as u64;
                self.current_row_index = 0;
                self.next_file += 1;
                self.reader = Some(builder.build().map_err(|error| {
                    invalid(format!("failed to read {}: {error}", path.display()))
                })?);
            }
            let next = self
                .reader
                .as_mut()
                .expect("reader initialized")
                .next()
                .transpose()
                .map_err(|error| {
                    invalid(format!("{}: failed to read batch: {error}", self.label))
                })?;
            match next {
                Some(batch) if batch.num_rows() > 0 => {
                    self.batch = Some(batch);
                    self.offset = 0;
                    return Ok(());
                }
                Some(_) => continue,
                None => {
                    self.reader = None;
                    self.batch = None;
                    if self.next_file >= self.files.len() {
                        return Ok(());
                    }
                    continue;
                }
            }
        }
    }

    /// Copy the current head row into the reusable row buffer without cloning
    /// the Arrow batch or allocating per-observation buffers.
    fn take_row(&mut self, row: &mut RowValues, schema: &CanonicalSchema) -> Result<()> {
        let Some(batch) = self.batch.as_ref() else {
            return Err(invalid(format!(
                "{}: merge cursor has no batch",
                self.label
            )));
        };
        let index = self.offset;
        let label = self.label.as_str();
        row.event_timestamp_ns = int64_value(batch.column(0), index, "event_timestamp_ns", label)?;
        let system = batch
            .column(1)
            .as_any()
            .downcast_ref::<Int64Array>()
            .ok_or_else(|| invalid(format!("{label}: system_timestamp_ns is not Int64")))?;
        row.system_timestamp_ns = if system.is_null(index) {
            None
        } else {
            Some(system.value(index))
        };
        let exchange = string_value(batch.column(2), index, "exchange", label)?;
        row.exchange.clear();
        row.exchange.push_str(exchange);
        row.instrument_id = int64_value(batch.column(3), index, "instrument_id", label)?;
        let symbol = string_value(batch.column(4), index, "symbol", label)?;
        row.symbol.clear();
        row.symbol.push_str(symbol);
        let stream_id = string_value(batch.column(5), index, "stream_id", label)?;
        row.stream_id.clear();
        row.stream_id.push_str(stream_id);
        reset_payload(row);
        for (field_index, field) in schema.fields.iter().enumerate() {
            let column = batch.column(6 + field_index);
            write_scalar(
                &mut row.payload[field_index],
                column,
                index,
                &field.kind,
                &field.definition.name,
                label,
            )?;
        }
        self.head = None;
        self.offset += 1;
        self.current_row_index += 1;
        Ok(())
    }
}

fn int64_value(column: &Arc<dyn Array>, index: usize, name: &str, label: &str) -> Result<i64> {
    Ok(column
        .as_any()
        .downcast_ref::<Int64Array>()
        .ok_or_else(|| invalid(format!("{label}: {name} is not Int64")))?
        .value(index))
}

fn string_value<'a>(
    column: &'a Arc<dyn Array>,
    index: usize,
    name: &str,
    label: &str,
) -> Result<&'a str> {
    Ok(column
        .as_any()
        .downcast_ref::<StringArray>()
        .ok_or_else(|| invalid(format!("{label}: {name} is not Utf8")))?
        .value(index))
}

fn reset_payload(row: &mut RowValues) {
    for slot in &mut row.payload {
        match slot {
            Some(Scalar::Text(buffer)) => buffer.clear(),
            Some(Scalar::Binary(buffer)) => buffer.clear(),
            other => *other = None,
        }
    }
}

/// Append one physical column value into a reusable payload slot.
fn write_scalar(
    slot: &mut Option<Scalar>,
    column: &Arc<dyn Array>,
    index: usize,
    kind: &FieldKind,
    name: &str,
    label: &str,
) -> Result<()> {
    if column.is_null(index) {
        *slot = None;
        return Ok(());
    }
    let any = column.as_any();
    let expected = |actual: &str| {
        invalid(format!(
            "{label}: {name}: unexpected physical type {actual}"
        ))
    };
    match kind {
        FieldKind::Boolean => {
            *slot = Some(Scalar::Boolean(
                any.downcast_ref::<arrow_array::BooleanArray>()
                    .ok_or_else(|| expected("boolean"))?
                    .value(index),
            ));
        }
        FieldKind::Int8 => {
            *slot = Some(Scalar::Signed(i128::from(
                any.downcast_ref::<arrow_array::Int8Array>()
                    .ok_or_else(|| expected("int8"))?
                    .value(index),
            )));
        }
        FieldKind::Int16 => {
            *slot = Some(Scalar::Signed(i128::from(
                any.downcast_ref::<arrow_array::Int16Array>()
                    .ok_or_else(|| expected("int16"))?
                    .value(index),
            )));
        }
        FieldKind::Int32 => {
            *slot = Some(Scalar::Signed(i128::from(
                any.downcast_ref::<arrow_array::Int32Array>()
                    .ok_or_else(|| expected("int32"))?
                    .value(index),
            )));
        }
        FieldKind::Int64 => {
            *slot = Some(Scalar::Signed(i128::from(
                any.downcast_ref::<Int64Array>()
                    .ok_or_else(|| expected("int64"))?
                    .value(index),
            )));
        }
        FieldKind::UInt8 => {
            *slot = Some(Scalar::Unsigned(u128::from(
                any.downcast_ref::<arrow_array::UInt8Array>()
                    .ok_or_else(|| expected("uint8"))?
                    .value(index),
            )));
        }
        FieldKind::UInt16 => {
            *slot = Some(Scalar::Unsigned(u128::from(
                any.downcast_ref::<arrow_array::UInt16Array>()
                    .ok_or_else(|| expected("uint16"))?
                    .value(index),
            )));
        }
        FieldKind::UInt32 => {
            *slot = Some(Scalar::Unsigned(u128::from(
                any.downcast_ref::<UInt32Array>()
                    .ok_or_else(|| expected("uint32"))?
                    .value(index),
            )));
        }
        FieldKind::UInt64 => {
            *slot = Some(Scalar::Unsigned(u128::from(
                any.downcast_ref::<UInt64Array>()
                    .ok_or_else(|| expected("uint64"))?
                    .value(index),
            )));
        }
        FieldKind::Float32 => {
            *slot = Some(Scalar::Float(f64::from(
                any.downcast_ref::<arrow_array::Float32Array>()
                    .ok_or_else(|| expected("float32"))?
                    .value(index),
            )));
        }
        FieldKind::Float64 => {
            *slot = Some(Scalar::Float(
                any.downcast_ref::<arrow_array::Float64Array>()
                    .ok_or_else(|| expected("float64"))?
                    .value(index),
            ));
        }
        FieldKind::Decimal128 { .. } => {
            *slot = Some(Scalar::Decimal(arrow_buffer::i256::from_i128(
                any.downcast_ref::<arrow_array::Decimal128Array>()
                    .ok_or_else(|| expected("decimal128"))?
                    .value(index),
            )));
        }
        FieldKind::Decimal256 { .. } => {
            *slot = Some(Scalar::Decimal(
                any.downcast_ref::<arrow_array::Decimal256Array>()
                    .ok_or_else(|| expected("decimal256"))?
                    .value(index),
            ));
        }
        FieldKind::String | FieldKind::Enum { .. } => {
            let text = any
                .downcast_ref::<StringArray>()
                .ok_or_else(|| expected("utf8"))?
                .value(index);
            match slot {
                Some(Scalar::Text(buffer)) => {
                    buffer.clear();
                    buffer.push_str(text);
                }
                other => *other = Some(Scalar::Text(text.to_owned())),
            }
        }
        FieldKind::Binary => {
            let bytes = any
                .downcast_ref::<BinaryArray>()
                .ok_or_else(|| expected("binary"))?
                .value(index);
            match slot {
                Some(Scalar::Binary(buffer)) => {
                    buffer.clear();
                    buffer.extend_from_slice(bytes);
                }
                other => *other = Some(Scalar::Binary(bytes.to_vec())),
            }
        }
        FieldKind::TimestampNs => {
            *slot = Some(Scalar::Timestamp(
                any.downcast_ref::<arrow_array::TimestampNanosecondArray>()
                    .ok_or_else(|| expected("timestamp"))?
                    .value(index),
            ));
        }
    }
    Ok(())
}

fn merge_error(error: MergeError) -> FinThesisError {
    match error {
        MergeError::EmptySources => invalid("canonical merge requires at least one input stream"),
        MergeError::TooManySources => invalid("too many canonical merge streams"),
        other => invalid(format!("canonical merge selection failed: {other}")),
    }
}

fn head_key(source_index: usize, head: &Head) -> Result<MergeKey> {
    let stream_rank = u32::try_from(source_index)
        .map_err(|_| invalid("canonical merge has too many concurrent input streams"))?;
    Ok(MergeKey::new(
        head.timestamp,
        stream_rank,
        head.file_index,
        head.row_index,
    ))
}

/// One bounded k-way merge pass over `sources`. Emits rows in the
/// deterministic order `(timestamp, source ordinal, file index, row index)`.
/// Ordering observations are recorded only when `recorder` is supplied (the
/// final pass), so multi-pass scratch merges never double count.
fn merge_pass<F>(
    sources: &[PassSource],
    schema: &CanonicalSchema,
    batch_rows: usize,
    mut recorder: Option<&mut IntegrityRecorder>,
    mut emit: F,
) -> Result<u64>
where
    F: FnMut(&RowValues, u32) -> Result<()>,
{
    let mut cursors = sources
        .iter()
        .enumerate()
        .map(|(index, source)| Cursor::new(source, index, batch_rows, schema))
        .collect::<Result<Vec<_>>>()?;
    let mut queue = HeadQueue::available_heads(cursors.len()).map_err(merge_error)?;
    for (index, cursor) in cursors.iter_mut().enumerate() {
        match cursor.ensure_head()? {
            Some(head) => {
                queue
                    .push(index, head_key(index, &head)?, head)
                    .map_err(merge_error)?;
            }
            None => queue.finish_source(index).map_err(merge_error)?,
        }
    }
    let mut row = RowValues {
        payload: vec![None; schema.fields.len()],
        ..RowValues::default()
    };
    let mut last_timestamp: Option<i64> = None;
    let mut emitted = 0u64;
    loop {
        let selected = match queue.next_head().map_err(merge_error)? {
            MergePoll::Ready(selected) => selected,
            MergePoll::Exhausted => break,
            MergePoll::Pending => {
                return Err(invalid("canonical merge source has no pending head"));
            }
        };
        let index = selected.source_index;
        let head = selected.event;
        let cursor = &mut cursors[index];
        cursor.take_row(&mut row, schema)?;
        if let Some(recorder) = recorder.as_deref_mut()
            && let Some(previous) = last_timestamp
        {
            recorder.ordering(row.event_timestamp_ns < previous, row.event_timestamp_ns)?;
        }
        emit(&row, head.provenance)?;
        last_timestamp = Some(row.event_timestamp_ns);
        emitted = emitted
            .checked_add(1)
            .ok_or_else(|| invalid("canonical merge row counter overflow"))?;
        match cursor.ensure_head()? {
            Some(next) => {
                queue
                    .push(index, head_key(index, &next)?, next)
                    .map_err(merge_error)?;
            }
            None => queue.finish_source(index).map_err(merge_error)?,
        }
    }
    Ok(emitted)
}

// -----------------------------------------------------------------------------
// Scratch run writer (bounded multi-pass merge)
// -----------------------------------------------------------------------------

struct RunWriter {
    run_schema: SchemaRef,
    writer: ArrowWriter<File>,
    builder: BatchBuilder,
    provenance: Vec<u32>,
    row_group_target: u64,
    limit_bytes: u64,
    path: PathBuf,
    rows: u64,
}

impl RunWriter {
    fn create(
        path: &Path,
        schema: &CanonicalSchema,
        row_group_target: u64,
        limit_bytes: u64,
    ) -> Result<Self> {
        let canonical = schema.arrow_schema();
        let mut fields = canonical
            .fields()
            .iter()
            .map(|field| (**field).clone())
            .collect::<Vec<_>>();
        fields.push(Field::new(RUN_PROVENANCE_COLUMN, DataType::UInt32, false));
        let run_schema = Arc::new(Schema::new(fields));
        let file = File::create(path)
            .map_err(|error| invalid(format!("failed to create {}: {error}", path.display())))?;
        let properties = WriterProperties::builder()
            .set_compression(Compression::ZSTD(ZstdLevel::try_new(3).map_err(
                |error| invalid(format!("invalid ZSTD compression level: {error}")),
            )?))
            .build();
        let writer = ArrowWriter::try_new(file, Arc::clone(&run_schema), Some(properties))
            .map_err(|error| invalid(format!("failed to initialize merge run writer: {error}")))?;
        Ok(Self {
            run_schema,
            writer,
            builder: BatchBuilder::new(schema)?,
            provenance: Vec::new(),
            row_group_target,
            limit_bytes,
            path: path.to_path_buf(),
            rows: 0,
        })
    }

    fn push(&mut self, row: &RowValues, provenance: u32) -> Result<()> {
        self.builder.push(row)?;
        self.provenance.push(provenance);
        self.rows += 1;
        if self.builder.estimated_bytes >= self.row_group_target {
            self.flush()?;
        }
        Ok(())
    }

    fn check_budget(&self) -> Result<()> {
        let written = self.writer.bytes_written() as u64;
        if written > self.limit_bytes {
            return Err(invalid(format!(
                "canonical merge scratch budget exceeded while writing {}: {written} bytes exceed the remaining {} bytes",
                self.path.display(),
                self.limit_bytes
            )));
        }
        Ok(())
    }

    fn flush(&mut self) -> Result<()> {
        if self.builder.count == 0 {
            return Ok(());
        }
        let batch = self.builder.finish()?.expect("nonempty merge run batch");
        let provenance = std::mem::take(&mut self.provenance);
        let mut columns = batch.columns().to_vec();
        columns.push(Arc::new(UInt32Array::from(provenance)));
        let run_batch = RecordBatch::try_new(Arc::clone(&self.run_schema), columns)
            .map_err(|error| invalid(format!("failed to assemble merge run batch: {error}")))?;
        self.writer
            .write(&run_batch)
            .map_err(|error| invalid(format!("failed to write merge run batch: {error}")))?;
        self.writer
            .flush()
            .map_err(|error| invalid(format!("failed to flush merge run batch: {error}")))?;
        self.check_budget()
    }

    fn finish(mut self) -> Result<u64> {
        self.flush()?;
        self.writer
            .close()
            .map_err(|error| invalid(format!("failed to finalize merge run: {error}")))?;
        let bytes = fs::metadata(&self.path)
            .map_err(|error| {
                invalid(format!(
                    "failed to inspect {}: {error}",
                    self.path.display()
                ))
            })?
            .len();
        if bytes > self.limit_bytes {
            return Err(invalid(format!(
                "canonical merge scratch budget exceeded: {} uses {bytes} bytes, remaining budget {} bytes",
                self.path.display(),
                self.limit_bytes
            )));
        }
        Ok(bytes)
    }
}

// -----------------------------------------------------------------------------
// Lineage aggregation
// -----------------------------------------------------------------------------

#[derive(Debug, Clone)]
struct DeclaredStream {
    stream_id: String,
    exchange: String,
    instrument_id: i64,
    symbol: String,
    instrument: Value,
}

#[derive(Debug, Default)]
struct StreamStats {
    rows: u64,
    contributions: BTreeMap<u32, u64>,
}

// -----------------------------------------------------------------------------
// Merge execution
// -----------------------------------------------------------------------------

/// Execute a homogeneous merge job and return registration evidence.
pub fn execute_canonical_merge(job: &CanonicalMergeJob) -> Result<Value> {
    job.validate()?;
    let _limits = crate::shared::historical::limits::LimitScope::enter(
        job.resources.normalization_limits,
        "canonical-merge".to_owned(),
    );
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
    // Verify every committed input (pinned manifest digest, schema identity,
    // physical files, sizes, digests, row counts, timestamp bounds) before
    // creating any staging or scratch directory.
    let inputs: Vec<VerifiedInput> = job
        .inputs
        .iter()
        .map(verify_input)
        .collect::<Result<Vec<_>>>()?;
    let schema = inputs[0].schema.clone();
    let fingerprint = schema.fingerprint();
    if schema.id != job.canonical_schema.id
        || schema.version != job.canonical_schema.version
        || fingerprint != job.canonical_schema.fingerprint
    {
        return Err(invalid(format!(
            "merge inputs declare canonical schema {} but the merge job pins {}@{} ({})",
            schema.reference(),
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
                input.root.display(),
                input.schema.reference(),
                schema.reference()
            )));
        }
    }
    if let Some(parent) = job.output.staging_path.parent() {
        fs::create_dir_all(parent).map_err(|error| {
            invalid(format!(
                "failed to create merge output parent {}: {error}",
                parent.display()
            ))
        })?;
    }
    let mut staging_guard = OwnedDirectory::create(&job.output.staging_path, "merge staging")?;
    let evidence = merge_verified_inputs(job, &inputs, &schema, &fingerprint, started)?;
    staging_guard.disarm();
    Ok(evidence)
}

fn merge_verified_inputs(
    job: &CanonicalMergeJob,
    inputs: &[VerifiedInput],
    schema: &CanonicalSchema,
    fingerprint: &str,
    started: Instant,
) -> Result<Value> {
    let plan = plan_merge(job, schema, inputs.len())?;

    // Declared output streams: every input stream identity is preserved. The
    // same stream identity contributed by several inputs merges into one
    // output stream; conflicting identities under one stream ID are rejected.
    let mut declared_map: BTreeMap<String, DeclaredStream> = BTreeMap::new();
    for (input_index, input) in inputs.iter().enumerate() {
        for stream in &input.streams {
            match declared_map.get(&stream.stream_id) {
                Some(existing)
                    if existing.exchange == stream.exchange
                        && existing.instrument_id == stream.instrument_id
                        && existing.symbol == stream.symbol => {}
                Some(existing) => {
                    return Err(invalid(format!(
                        "conflicting stream identity for {}: input {} declares {}.{}.{} but another input declares {}.{}.{}",
                        stream.stream_id,
                        input_index + 1,
                        stream.exchange,
                        stream.instrument_id,
                        stream.symbol,
                        existing.exchange,
                        existing.instrument_id,
                        existing.symbol
                    )));
                }
                None => {
                    declared_map.insert(
                        stream.stream_id.clone(),
                        DeclaredStream {
                            stream_id: stream.stream_id.clone(),
                            exchange: stream.exchange.clone(),
                            instrument_id: stream.instrument_id,
                            symbol: stream.symbol.clone(),
                            instrument: stream.instrument.clone(),
                        },
                    );
                }
            }
        }
    }
    if declared_map.is_empty() {
        return Err(invalid("merge inputs declare no stream identities"));
    }
    let declared_streams: Vec<DeclaredStream> = declared_map.into_values().collect();
    let stream_index: HashMap<&str, usize> = declared_streams
        .iter()
        .enumerate()
        .map(|(index, stream)| (stream.stream_id.as_str(), index))
        .collect();

    // Bounded fan-in: multi-pass through scratch Parquet runs when inputs
    // exceed the fan-in permitted by the resource budget.
    let scratch_budget = job.resources.scratch_budget_bytes;
    let mut scratch_guard: Option<OwnedDirectory> = None;
    let mut scratch_bytes: u64 = 0;
    let mut pass_count: u32 = 0;
    let mut pending: Vec<PassSource> = inputs
        .iter()
        .enumerate()
        .map(|(index, input)| PassSource {
            files: input.files.iter().map(|file| file.path.clone()).collect(),
            provenance: Provenance::Fixed(u32::try_from(index).expect("bounded input count")),
        })
        .collect();
    if pending.len() > plan.fan_in {
        let scratch_root = job.resources.scratch_path.clone();
        fs::create_dir_all(&scratch_root).map_err(|error| {
            invalid(format!(
                "failed to create merge scratch root {}: {error}",
                scratch_root.display()
            ))
        })?;
        let scratch_dir =
            scratch_root.join(format!("canonical-merge-{}-{}", job.job_id, job.dataset_id));
        let guard = OwnedDirectory::create(&scratch_dir, "merge scratch")?;
        scratch_guard = Some(guard);
        while pending.len() > plan.fan_in {
            let directory = scratch_guard
                .as_ref()
                .expect("scratch")
                .path()
                .to_path_buf();
            let mut next = Vec::new();
            for (group_index, group) in pending.chunks(plan.fan_in).enumerate() {
                let remaining = scratch_budget.saturating_sub(scratch_bytes);
                if remaining == 0 {
                    return Err(invalid(format!(
                        "canonical merge scratch_budget_bytes ({scratch_budget}) is exhausted during multi-pass merging; increase scratch_budget_bytes"
                    )));
                }
                let run_path = directory.join(format!("run-{pass_count}-{group_index}.parquet"));
                let mut run = RunWriter::create(
                    &run_path,
                    schema,
                    job.resources.parquet.row_group_target_bytes,
                    remaining,
                )?;
                merge_pass(group, schema, plan.batch_rows, None, |row, provenance| {
                    run.push(row, provenance)
                })?;
                let bytes = run.finish()?;
                scratch_bytes = scratch_bytes
                    .checked_add(bytes)
                    .ok_or_else(|| invalid("canonical merge scratch byte counter overflow"))?;
                next.push(PassSource {
                    files: vec![run_path],
                    provenance: Provenance::Column,
                });
            }
            pending = next;
            pass_count += 1;
        }
    }

    // Final merge pass writes the canonical publication and aggregates exact
    // per-input and per-stream lineage from the original input ordinals.
    let mut writer = CustomParquetWriter::new(
        &job.output.staging_path,
        schema,
        job.resources.parquet.clone(),
    )?;
    let mut recorder = IntegrityRecorder::new("canonical-merge", "canonical-merge");
    let mut per_input_rows = vec![0u64; inputs.len()];
    let mut stream_stats: Vec<StreamStats> = declared_streams
        .iter()
        .map(|_| StreamStats::default())
        .collect();
    let mut provenance_error: Option<FinThesisError> = None;
    let total_rows = merge_pass(
        &pending,
        schema,
        plan.batch_rows,
        Some(&mut recorder),
        |row, provenance| {
            let Some(index) = stream_index.get(row.stream_id.as_str()) else {
                provenance_error = Some(invalid(format!(
                    "merge row stream identity {:?} was not declared by any input publication",
                    row.stream_id
                )));
                return Ok(());
            };
            let declared = &declared_streams[*index];
            if row.exchange != declared.exchange
                || row.instrument_id != declared.instrument_id
                || row.symbol != declared.symbol
            {
                provenance_error = Some(invalid(format!(
                    "merge row stream {} envelope identity disagrees with the declared stream identity",
                    row.stream_id
                )));
                return Ok(());
            }
            let ordinal = provenance as usize;
            if ordinal >= inputs.len() {
                provenance_error = Some(invalid(format!(
                    "merge provenance ordinal {ordinal} is outside the {} merge inputs",
                    inputs.len()
                )));
                return Ok(());
            }
            writer.write_row(row)?;
            per_input_rows[ordinal] += 1;
            let stats = &mut stream_stats[*index];
            stats.rows += 1;
            *stats.contributions.entry(provenance).or_insert(0) += 1;
            Ok(())
        },
    )?;
    if let Some(error) = provenance_error {
        return Err(error);
    }
    if total_rows == 0 {
        return Err(invalid("canonical merge produced no observations"));
    }
    writer.finish()?;
    let metrics = writer.metrics().clone();

    // Shared integrity policy evaluation for merge-level ordering
    // observations, then propagation of upstream degraded inputs.
    let outcome = recorder.evaluate(&job.integrity_policy)?;
    if outcome.failed {
        return Err(FinThesisError::RecordIntegrity {
            category: crate::shared::validation::IntegrityCategory::TimestampRegression,
            message: format!(
                "canonical merge violated the integrity policy: {}",
                violation_messages(&outcome.evaluation)
            ),
        });
    }
    let degraded_sources: Vec<Value> = inputs
        .iter()
        .enumerate()
        .filter(|(_, input)| input.integrity_status != "ok")
        .map(|(index, input)| {
            json!({
                "input": index + 1,
                "dataset_id": input.dataset_id,
                "path": input.root.to_string_lossy(),
                "manifest_sha256": input.manifest_sha256,
                "integrity_status": input.integrity_status,
            })
        })
        .collect();
    let degraded_by_source = !degraded_sources.is_empty();
    let final_status = if outcome.status != "ok" || degraded_by_source {
        "degraded"
    } else {
        "ok"
    };
    let evaluation_status = if final_status == "degraded" {
        "degraded"
    } else {
        "clean"
    };
    let mut evaluation = outcome.evaluation.clone();
    if let Some(object) = evaluation.as_object_mut() {
        object.insert("status".into(), json!(evaluation_status));
        object.insert("merge_level_status".into(), json!(outcome.status));
        object.insert("degraded_by_source".into(), json!(degraded_by_source));
        object.insert(
            "source_integrity".into(),
            json!({
                "degraded_inputs": degraded_sources.len(),
                "inputs": inputs
                    .iter()
                    .enumerate()
                    .map(|(index, input)| json!({
                        "input": index + 1,
                        "dataset_id": input.dataset_id,
                        "manifest_sha256": input.manifest_sha256,
                        "integrity_status": input.integrity_status,
                    }))
                    .collect::<Vec<_>>(),
            }),
        );
    }
    let ordering_regressions = recorder.metrics.global.timestamp_regression.violations;
    let ordering_observations = recorder.metrics.global.timestamp_regression.eligible;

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

    // Output streams preserve every input stream identity with exact row
    // accounting and one source span per contributing input publication.
    let streams: Vec<ManifestStream> = declared_streams
        .iter()
        .enumerate()
        .map(|(index, declared)| {
            let stats = &stream_stats[index];
            ManifestStream {
                stream_id: declared.stream_id.clone(),
                directory: "data".to_owned(),
                sources: stats
                    .contributions
                    .iter()
                    .map(|(ordinal, rows)| ManifestSpan {
                        task_id: u64::from(*ordinal) + 1,
                        start_row: 0,
                        end_row: *rows,
                    })
                    .collect(),
                instrument: Some(declared.instrument.clone()),
                rows: Some(stats.rows),
            }
        })
        .collect();

    let merge_inputs: Vec<ManifestMergeInput> = inputs
        .iter()
        .enumerate()
        .map(|(index, input)| {
            let streams: Vec<ManifestMergeStream> = input
                .streams
                .iter()
                .map(|stream| ManifestMergeStream {
                    stream_id: stream.stream_id.clone(),
                    instrument: stream.instrument.clone(),
                    rows: Some(stream.rows),
                })
                .collect();
            let first = input.streams.first();
            ManifestMergeInput {
                path: input.root.to_string_lossy().into_owned(),
                manifest_sha256: input.manifest_sha256.clone(),
                rows: per_input_rows[index],
                dataset_id: input.dataset_id,
                stream_id: first
                    .map(|stream| stream.stream_id.clone())
                    .unwrap_or_default(),
                instrument: first
                    .map(|stream| stream.instrument.clone())
                    .unwrap_or_else(|| json!({})),
                streams,
                recordings: input.recordings.clone(),
                source_publications: input.source_publications.clone(),
            }
        })
        .collect();

    let mut resolved_map: BTreeMap<(String, i64, String), Value> = BTreeMap::new();
    for stream in &declared_streams {
        resolved_map.insert(
            (
                stream.exchange.clone(),
                stream.instrument_id,
                stream.symbol.clone(),
            ),
            json!({"instrument": stream.instrument.clone()}),
        );
    }
    let resolved_instruments: Vec<Value> = resolved_map.into_values().collect();

    let duration_ms = started.elapsed().as_millis() as u64;
    let passes = pass_count + 1;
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
            fingerprint: fingerprint.to_owned(),
            document: job.canonical_schema.document.clone(),
        },
        normalization_profile: None,
        instrument_namespace: job.instrument_namespace.clone(),
        resolved_instruments,
        streams,
        source_tasks: (0..inputs.len() as u64).map(|index| index + 1).collect(),
        files,
        events_written: total_rows,
        files_written: writer.files().len() as u64,
        start_timestamp_ns: metrics.start_timestamp_ns,
        end_timestamp_ns: metrics.end_timestamp_ns,
        input: None,
        merge_inputs,
        integrity_status: final_status.to_owned(),
        integrity_evaluation: evaluation,
        processing_metrics: json!({
            "inputs": inputs.len(),
            "input_rows": inputs.iter().map(|input| input.events_written).sum::<u64>(),
            "merged_rows": total_rows,
            "per_input_rows": per_input_rows,
            "ordering_regressions": ordering_regressions,
            "ordering_observations": ordering_observations,
            "merge_passes": passes,
            "fan_in": plan.fan_in,
            "batch_rows": plan.batch_rows,
            "scratch_bytes": scratch_bytes,
            "duration_ms": duration_ms,
        }),
    };
    write_manifest_and_publish(
        &job.output.staging_path,
        &job.output.dataset_path,
        &manifest,
    )?;
    drop(scratch_guard);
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
