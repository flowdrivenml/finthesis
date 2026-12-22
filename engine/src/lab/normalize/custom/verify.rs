//! Independent physical verification of committed custom canonical
//! publications and the authoritative registration evidence they produce.
//!
//! Verification always re-reads and re-hashes the committed bytes; the
//! manifest digests were computed incrementally during writing. Registration
//! evidence is derived from the single verification pass.

use std::{
    fs,
    path::Path,
    time::{SystemTime, UNIX_EPOCH},
};

use arrow_schema::SchemaRef;
use serde_json::json;

use crate::{
    historical::normalize::custom::manifest::{
        ManifestKind, PublicationStream, manifest_path, sha256_bytes,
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

/// Verify a committed custom canonical publication from its manifest and
/// physical files, returning authoritative registration evidence.
pub fn verify_custom_publication(root: &Path) -> Result<serde_json::Value> {
    #[cfg(any(test, feature = "normalization-test-hooks"))]
    VERIFICATION_PASSES.fetch_add(1, std::sync::atomic::Ordering::SeqCst);

    let (manifest, manifest_bytes, root) =
        crate::historical::normalize::custom::manifest::read_committed_manifest(root)?;
    let kind = manifest.kind()?;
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
    // Chronological consistency across the committed publication.
    for file in manifest.files.windows(2) {
        let (previous_end, next_start) =
            match (file[0].end_timestamp_ns, file[1].start_timestamp_ns) {
                (Some(previous_end), Some(next_start)) => (previous_end, next_start),
                _ => continue,
            };
        if next_start < previous_end {
            return Err(invalid(format!(
                "publication files are not chronologically ordered: {} ends at {previous_end} after {} starts at {next_start}",
                file[0].path, file[1].path
            )));
        }
    }
    let manifest_sha256 = sha256_bytes(&manifest_bytes);
    let manifest_value = serde_json::to_value(&manifest)
        .map_err(|error| invalid(format!("failed to encode manifest evidence: {error}")))?;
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
                .or_else(|| manifest.resolved_instruments.first())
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
    let operation = match kind {
        ManifestKind::Normalize => "normalize_custom",
        ManifestKind::Merge => "merge_custom",
    };
    let evidence = json!({
        "registration_version": 1,
        "schema_version": 1,
        "operation": operation,
        "kind": "canonical_custom_publication",
        "verified": true,
        "path": root.to_string_lossy(),
        "manifest_path": manifest_path(&root).to_string_lossy(),
        "manifest_sha256": manifest_sha256,
        "job_id": manifest.job_id,
        "dataset_id": manifest.dataset_id,
        "engine_dataset_id": manifest.dataset_id.to_string(),
        "instrument_namespace": manifest.instrument_namespace,
        "canonical_schema": manifest.canonical_schema,
        "normalization_profile": manifest.normalization_profile,
        "streams": streams,
        "stream": streams.first().cloned(),
        "input": manifest.input,
        "merge_inputs": crate::historical::normalize::custom::manifest::merge_inputs_evidence(&manifest),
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
    });
    Ok(evidence)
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
