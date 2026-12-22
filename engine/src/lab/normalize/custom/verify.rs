//! Independent physical verification of committed custom canonical
//! publications and the authoritative registration evidence they produce.
//!
//! Verification always re-reads and re-hashes the committed bytes; the
//! manifest digests were computed incrementally during writing. Registration
//! evidence and merge input verification are derived from one shared pass so
//! the Engine never implements two independent verification frameworks.

use std::{
    collections::BTreeSet,
    fs,
    path::{Path, PathBuf},
    time::{SystemTime, UNIX_EPOCH},
};

use arrow_schema::SchemaRef;
use serde_json::json;

use crate::{
    historical::normalize::custom::manifest::{
        CustomManifest, ManifestKind, PublicationStream, manifest_path, read_committed_manifest,
        sha256_bytes,
    },
    shared::{
        canonical_schema::CanonicalSchema,
        error::{FinThesisError, Result},
    },
};

fn invalid(message: impl Into<String>) -> FinThesisError {
    FinThesisError::InvalidConfiguration(message.into())
}

/// Verification pass counter for deterministic regression tests. Only compiled
/// with the test-hook feature; production builds carry no instrumentation.
#[cfg(any(test, feature = "normalization-test-hooks"))]
pub static VERIFICATION_PASSES: std::sync::atomic::AtomicUsize =
    std::sync::atomic::AtomicUsize::new(0);

#[cfg(any(test, feature = "normalization-test-hooks"))]
pub fn verification_count() -> usize {
    VERIFICATION_PASSES.load(std::sync::atomic::Ordering::SeqCst)
}

#[cfg(any(test, feature = "normalization-test-hooks"))]
pub fn reset_verification_count() {
    VERIFICATION_PASSES.store(0, std::sync::atomic::Ordering::SeqCst);
}

/// One physically verified primary file of a committed publication.
#[derive(Debug, Clone)]
pub struct VerifiedFile {
    pub path: PathBuf,
    pub relative_path: String,
    pub rows: u64,
    pub row_groups: u64,
    pub start_timestamp_ns: Option<i64>,
    pub end_timestamp_ns: Option<i64>,
    pub size_bytes: u64,
    pub sha256: String,
}

/// A committed publication whose manifest, schema and physical files have
/// been verified once against each other.
#[derive(Debug, Clone)]
pub struct VerifiedPublication {
    pub root: PathBuf,
    pub manifest: CustomManifest,
    pub manifest_sha256: String,
    pub schema: CanonicalSchema,
    pub files: Vec<VerifiedFile>,
}

impl VerifiedPublication {
    pub fn kind(&self) -> Result<ManifestKind> {
        self.manifest.kind()
    }
}

/// Verify a committed publication and, when supplied, bind it to the pinned
/// manifest digest before any physical file is read.
pub fn verify_committed_publication_pinned(
    root: &Path,
    expected_manifest_sha256: Option<&str>,
) -> Result<VerifiedPublication> {
    let (manifest, manifest_bytes, root) = read_committed_manifest(root)?;
    let manifest_sha256 = sha256_bytes(&manifest_bytes);
    if let Some(expected) = expected_manifest_sha256
        && manifest_sha256 != expected
    {
        return Err(invalid(format!(
            "publication {} changed since preparation: expected manifest digest {expected} but verified {manifest_sha256}",
            root.display()
        )));
    }
    manifest.kind()?;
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
    verify_stream_inventory(&manifest)?;
    let expected_schema = schema.arrow_schema();
    if manifest.files.len() as u64 != manifest.files_written {
        return Err(invalid(
            "manifest files_written disagrees with its physical file inventory",
        ));
    }
    let mut seen_paths = BTreeSet::new();
    let mut files = Vec::with_capacity(manifest.files.len());
    let mut rows_total: u64 = 0;
    let mut min_start: Option<i64> = None;
    let mut max_end: Option<i64> = None;
    for file in &manifest.files {
        let relative = Path::new(&file.path);
        if relative.is_absolute()
            || relative.as_os_str().is_empty()
            || relative.components().any(|c| c.as_os_str() == "..")
        {
            return Err(invalid(format!(
                "manifest file path escapes the publication: {}",
                file.path
            )));
        }
        if !seen_paths.insert(file.path.as_str()) {
            return Err(invalid(format!(
                "manifest declares duplicate physical file path: {}",
                file.path
            )));
        }
        let path = safe_publication_file(&root, relative)?;
        let metadata = fs::metadata(&path)
            .map_err(|error| invalid(format!("failed to inspect {}: {error}", path.display())))?;
        if metadata.len() != file.size_bytes {
            return Err(invalid(format!(
                "physical file size {} disagrees with the manifest size {}",
                metadata.len(),
                file.size_bytes
            )));
        }
        let sha256 =
            crate::historical::normalize::manifest::file_sha256(&path).map_err(|error| {
                FinThesisError::SourceRead {
                    path: path.clone(),
                    source: error,
                }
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
        files.push(VerifiedFile {
            path,
            relative_path: file.path.clone(),
            rows: file.rows,
            row_groups: file.row_groups,
            start_timestamp_ns: file.start_timestamp_ns,
            end_timestamp_ns: file.end_timestamp_ns,
            size_bytes: file.size_bytes,
            sha256,
        });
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
    // Chronological consistency across the committed publication.
    for file in files.windows(2) {
        let (previous_end, next_start) =
            match (file[0].end_timestamp_ns, file[1].start_timestamp_ns) {
                (Some(previous_end), Some(next_start)) => (previous_end, next_start),
                _ => continue,
            };
        if next_start < previous_end {
            return Err(invalid(format!(
                "publication files are not chronologically ordered: {} ends at {previous_end} after {} starts at {next_start}",
                file[0].relative_path, file[1].relative_path
            )));
        }
    }
    Ok(VerifiedPublication {
        root,
        manifest,
        manifest_sha256,
        schema,
        files,
    })
}

/// Verify a committed publication against its own manifest evidence.
pub fn verify_committed_publication(root: &Path) -> Result<VerifiedPublication> {
    verify_committed_publication_pinned(root, None)
}

/// Resolve one manifest-relative primary file, rejecting traversal, symlinked
/// path components and paths that resolve outside the publication root.
fn safe_publication_file(root: &Path, relative: &Path) -> Result<PathBuf> {
    let mut current = root.to_path_buf();
    for component in relative.components() {
        current.push(component);
        if current.is_symlink() {
            return Err(invalid(format!(
                "manifest file path traverses a symbolic link: {}",
                current.display()
            )));
        }
    }
    let path = current;
    if !path.is_file() {
        return Err(invalid(format!(
            "manifest file is missing or not a regular file: {}",
            path.display()
        )));
    }
    let canonical = path.canonicalize().map_err(|error| {
        invalid(format!(
            "manifest file cannot be resolved {}: {error}",
            path.display()
        ))
    })?;
    if !canonical.starts_with(root) {
        return Err(invalid(format!(
            "manifest file resolves outside the publication: {}",
            path.display()
        )));
    }
    Ok(path)
}

/// Stream inventory invariants: unique stream identities and exact per-stream
/// row accounting for multi-stream (merged) publications.
fn verify_stream_inventory(manifest: &CustomManifest) -> Result<()> {
    if manifest.streams.is_empty() {
        return Err(invalid("manifest declares no streams"));
    }
    let mut identities = BTreeSet::new();
    let mut declared_rows: Option<u64> = Some(0);
    for stream in &manifest.streams {
        if stream.stream_id.trim().is_empty() {
            return Err(invalid("manifest stream identity must not be empty"));
        }
        let instrument = stream.instrument.as_ref();
        let key = (
            stream.stream_id.clone(),
            instrument
                .and_then(|value| value.get("exchange"))
                .and_then(serde_json::Value::as_str)
                .map(str::to_owned),
            instrument
                .and_then(|value| value.get("instrument_id"))
                .and_then(serde_json::Value::as_i64),
            instrument
                .and_then(|value| value.get("symbol"))
                .and_then(serde_json::Value::as_str)
                .map(str::to_owned),
        );
        if !identities.insert(key) {
            return Err(invalid(format!(
                "manifest declares duplicate stream identity: {}",
                stream.stream_id
            )));
        }
        match stream.rows {
            Some(rows) => {
                declared_rows = declared_rows.map(|total| total.saturating_add(rows));
            }
            None => {
                if manifest.streams.len() > 1 {
                    return Err(invalid(format!(
                        "multi-stream publication must declare rows for stream {}",
                        stream.stream_id
                    )));
                }
                declared_rows = None;
            }
        }
    }
    if manifest.streams.len() > 1
        && declared_rows.is_some_and(|rows| rows != manifest.events_written)
    {
        return Err(invalid("manifest stream rows disagree with events_written"));
    }
    if manifest.streams.len() == 1
        && let Some(rows) = declared_rows
        && rows != manifest.events_written
    {
        return Err(invalid("manifest stream rows disagree with events_written"));
    }
    // Every stream instrument must be part of the declared resolved inventory.
    if !manifest.resolved_instruments.is_empty() {
        for stream in &manifest.streams {
            if let Some(instrument) = &stream.instrument {
                let found = manifest.resolved_instruments.iter().any(|entry| {
                    let candidate = &entry["instrument"];
                    candidate.get("exchange") == instrument.get("exchange")
                        && candidate.get("instrument_id") == instrument.get("instrument_id")
                        && candidate.get("symbol") == instrument.get("symbol")
                });
                if !found {
                    return Err(invalid(format!(
                        "manifest stream {} declares an instrument absent from resolved_instruments",
                        stream.stream_id
                    )));
                }
            }
        }
    }
    Ok(())
}

/// Verify a committed custom canonical publication from its manifest and
/// physical files, returning authoritative registration evidence.
pub fn verify_custom_publication(root: &Path) -> Result<serde_json::Value> {
    #[cfg(any(test, feature = "normalization-test-hooks"))]
    VERIFICATION_PASSES.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
    let verified = verify_committed_publication(root)?;
    Ok(registration_evidence(&verified))
}

/// Build the versioned registration evidence document from one verification.
pub fn registration_evidence(verified: &VerifiedPublication) -> serde_json::Value {
    let manifest = &verified.manifest;
    let manifest_path = manifest_path(&verified.root);
    let verified_files: Vec<serde_json::Value> = verified
        .files
        .iter()
        .map(|file| {
            json!({
                "path": file.relative_path,
                "sha256": file.sha256,
                "size_bytes": file.size_bytes,
                "rows": file.rows,
                "row_groups": file.row_groups,
                "start_timestamp_ns": file.start_timestamp_ns,
                "end_timestamp_ns": file.end_timestamp_ns,
            })
        })
        .collect();
    let created_at_ns = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_nanos() as i64)
        .unwrap_or(0);
    let streams: Vec<PublicationStream> = manifest
        .streams
        .iter()
        .map(|stream| {
            let instrument = stream
                .instrument
                .as_ref()
                .or_else(|| {
                    manifest
                        .resolved_instruments
                        .first()
                        .map(|entry| &entry["instrument"])
                })
                .cloned()
                .unwrap_or_else(|| json!({}));
            PublicationStream {
                exchange: instrument["exchange"]
                    .as_str()
                    .unwrap_or_default()
                    .to_owned(),
                instrument_id: instrument["instrument_id"].as_i64().unwrap_or(0),
                symbol: instrument["symbol"].as_str().unwrap_or_default().to_owned(),
                stream_id: stream.stream_id.clone(),
            }
        })
        .collect();
    let operation = match verified.kind() {
        Ok(ManifestKind::Normalize) => "normalize_custom",
        Ok(ManifestKind::Merge) => "merge_custom",
        Err(_) => "normalize_custom",
    };
    let manifest_value = serde_json::to_value(manifest).unwrap_or_default();
    json!({
        "registration_version": 1,
        "schema_version": 1,
        "operation": operation,
        "kind": "canonical_custom_publication",
        "verified": true,
        "path": verified.root.to_string_lossy(),
        "manifest_path": manifest_path.to_string_lossy(),
        "manifest_sha256": verified.manifest_sha256,
        "job_id": manifest.job_id,
        "dataset_id": manifest.dataset_id,
        "engine_dataset_id": manifest.dataset_id.to_string(),
        "instrument_namespace": manifest.instrument_namespace,
        "canonical_schema": manifest.canonical_schema,
        "normalization_profile": manifest.normalization_profile,
        "streams": streams,
        "stream": streams.first().cloned(),
        "input": manifest.input,
        "merge_inputs": crate::historical::normalize::custom::manifest::merge_inputs_evidence(manifest),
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
    })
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
    use arrow_array::{Array, Int64Array};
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
