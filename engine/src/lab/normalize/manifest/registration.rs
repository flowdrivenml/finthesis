//! Registration is an Engine interpretation of a committed normalization.
//! Fresh execution supplies the in-memory seal. Recovery has no such authority
//! and checks the requested physical artifacts against the persisted sidecar.
use super::{
    DatasetManifest, RawInputs, Seal,
    checksums::{Stamp, artifact, invalid, validate_name, verify_entries},
    inspect_auxiliary_files, inspect_parquet_file, inspect_parquet_files,
};
use crate::historical::{
    config::wire,
    job::{ContentType, ProcessingJob, validate_processing_job_structure},
    normalize::{ProcessingResult, hex_digest, metrics::IntegrityStatus, streams::SourceSpan},
};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet, HashSet},
    error::Error,
    fs, io,
    path::{Path, PathBuf},
};

type Result<T> = std::result::Result<T, Box<dyn Error>>;

pub fn committed(result: &ProcessingResult, raw: Option<&RawInputs>) -> Result<Value> {
    let root = result
        .manifest_path
        .as_deref()
        .and_then(|path| Path::new(path).parent())
        .ok_or_else(|| invalid("Complete normalization lacks a manifest"))?;
    let seal = result
        .seal
        .as_deref()
        .ok_or_else(|| invalid("Missing in-process commit seal"))?;
    evidence(root, &[], Some(seal), raw, None)
}

pub fn validate(root: &Path, selected: &[String], raw_root: Option<&Path>) -> Result<Value> {
    evidence(root, selected, None, None, raw_root)
}

struct Metadata {
    root: PathBuf,
    stored: BTreeMap<String, String>,
    publication_checksums_sha256: String,
    metadata: BTreeMap<String, String>,
    manifest: DatasetManifest,
    job: ProcessingJob,
    manifest_bytes: Vec<u8>,
    job_bytes: Vec<u8>,
    effective_runtime: Value,
}

/// Validate the provenance documents once. The merger consumes payloads
/// independently and needs the authenticated inventory without a physical scan.
fn load(root: &Path) -> Result<Metadata> {
    if root.is_symlink() {
        return Err(invalid("Dataset root must not be a symlink").into());
    }
    let root = root.canonicalize()?;
    let bytes = fs::read(artifact(&root, "publication-checksums.json")?)?;
    let publication_checksums_sha256 = hex_digest(Sha256::digest(&bytes));
    let stored: BTreeMap<String, String> = serde_json::from_slice(&bytes)?;
    drop(bytes);
    let mut metadata = BTreeMap::new();
    let mut read = |name: &str| -> Result<Vec<u8>> {
        let bytes = fs::read(artifact(&root, name)?)?;
        let hash = hex_digest(Sha256::digest(&bytes));
        if stored.get(name) != Some(&hash) {
            return Err(invalid(format!("Committed metadata checksum mismatch: {name}")).into());
        }
        metadata.insert(name.to_string(), hash);
        Ok(bytes)
    };
    let manifest_bytes = read("manifest.json")?;
    let job_bytes = read("processing-job.json")?;
    let effective_runtime = serde_json::from_slice(&read("processing-runtime.json")?)?;
    for name in ["processing-job", "processing-runtime"] {
        let file = format!("{name}.json");
        let checksum = format!("{name}.sha256");
        let bytes = fs::read(artifact(&root, &checksum)?)?;
        if bytes != format!("{}  {file}\n", metadata[&file]).as_bytes() {
            return Err(invalid(format!("Invalid committed {name} provenance checksum")).into());
        }
        if stored.contains_key(&checksum) {
            let hash = hex_digest(Sha256::digest(bytes));
            if stored[&checksum] != hash {
                return Err(
                    invalid(format!("Committed metadata checksum mismatch: {checksum}")).into(),
                );
            }
            metadata.insert(checksum, hash);
        }
    }
    if stored.contains_key("processing-job.sha256")
        != stored.contains_key("processing-runtime.sha256")
    {
        return Err(invalid("Incomplete publication provenance inventory").into());
    }
    let manifest: DatasetManifest = serde_json::from_slice(&manifest_bytes)?;
    let job: ProcessingJob = serde_json::from_slice(&job_bytes)?;
    validate_metadata(&root, &manifest, &job)?;
    Ok(Metadata {
        root,
        stored,
        publication_checksums_sha256,
        metadata,
        manifest,
        job,
        manifest_bytes,
        job_bytes,
        effective_runtime,
    })
}

pub(crate) fn admission(root: &Path) -> io::Result<BTreeMap<String, String>> {
    load(root)
        .map(|data| data.stored)
        .map_err(|error| invalid(error.to_string()))
}

fn evidence(
    root: &Path,
    selected: &[String],
    seal: Option<&Seal>,
    pinned: Option<&RawInputs>,
    raw_root: Option<&Path>,
) -> Result<Value> {
    let Metadata {
        root,
        stored,
        publication_checksums_sha256,
        metadata,
        manifest,
        job,
        manifest_bytes,
        job_bytes,
        effective_runtime,
    } = load(root)?;
    let submission = job.tasks[0].raw_schema[wire::SUBMISSION_SHA256].as_str();
    let selected_names: BTreeSet<_> = selected.iter().map(String::as_str).collect();
    if selected_names.len() != selected.len() {
        return Err(invalid("Duplicate selected primary path").into());
    }
    let mut names = BTreeSet::new();
    let mut entries = Vec::new();
    let mut directories = BTreeSet::new();
    let mut bytes = 0u64;
    let mut add = |name: &str, size: u64, include: bool| -> Result<()> {
        validate_name(name)?;
        if !names.insert(name.to_owned())
            || metadata.contains_key(name)
            || matches!(
                name,
                "processing-runtime.sha256"
                    | "processing-job.sha256"
                    | "publication-checksums.json"
            )
        {
            return Err(invalid(format!("Duplicate or reserved inventory path: {name}")).into());
        }
        bytes = bytes
            .checked_add(size)
            .ok_or_else(|| invalid("Inventory byte count overflow"))?;
        if include {
            entries.push((name.to_owned(), Some(size)));
        }
        Ok(())
    };
    let mut selected_stamps = BTreeMap::new();
    for file in &manifest.files {
        let include = selected.is_empty() || selected_names.contains(file.path.as_str());
        add(&file.path, file.size_bytes, include)?;
        if include {
            if !selected.is_empty() {
                selected_stamps.insert(
                    file.path.as_str(),
                    Stamp::read(&artifact(&root, &file.path)?)?,
                );
            }
            directories.insert(parent(&file.path));
        }
    }
    if selected_stamps.len() != selected.len() {
        return Err(invalid("Selected primary file is absent from the committed manifest").into());
    }
    for file in &manifest.auxiliary_files {
        add(
            &file.path,
            file.size_bytes,
            selected.is_empty()
                || manifest.content_type == ContentType::Depth
                    && directories.contains(parent(&file.path)),
        )?;
    }
    let hashes = verify_entries(
        &root,
        entries,
        Some(&stored),
        !selected.is_empty(),
        seal,
        metadata,
    )?;
    // Fresh processing already established footer statistics and directory
    // membership during manifest construction. Never reopen those Parquets.
    if seal.is_none() {
        if selected.is_empty() {
            if inspect_parquet_files(&root)? != manifest.files
                || inspect_auxiliary_files(&root)? != manifest.auxiliary_files
            {
                return Err(invalid("Committed file inventory differs from manifest").into());
            }
        } else {
            for file in manifest
                .files
                .iter()
                .filter(|file| selected_names.contains(file.path.as_str()))
            {
                if inspect_parquet_file(&root, &root.join(&file.path))? != *file {
                    return Err(invalid(format!(
                        "Selected Parquet differs from manifest: {}",
                        file.path
                    ))
                    .into());
                }
            }
        }
    }
    let mut summaries = file_summaries(&manifest, &job, &selected_names)?;
    // Local file identities only belong to transient selection checks. A
    // portable registration receipt must survive a copy or a device change.
    if !selected.is_empty() {
        for summary in &mut summaries {
            let path = summary["path"]
                .as_str()
                .ok_or_else(|| invalid("Invalid file path"))?;
            let stamp = &selected_stamps[path];
            stamp.unchanged(&root.join(path))?;
            summary["physical_identity"] = json!(stamp.identity());
        }
    }
    let mut evidence = json!({
        "registration_version": 1, "schema_version": 1, "verified": true,
        "operation": "normalize", "content_type": manifest.content_type,
        "bytes_written": bytes, "path": root, "manifest_path": root.join("manifest.json"),
        "manifest_sha256": hashes["manifest.json"],
        "publication_checksums_sha256": publication_checksums_sha256,
        "processing_job_sha256": hashes["processing-job.json"],
        "processing_runtime_sha256": hashes["processing-runtime.json"],
        "instrument_namespace": manifest.instrument_namespace,
        "engine_dataset_id": manifest.dataset_id.to_string(),
        "job_id": manifest.job_id, "submitted_sha256": submission,
    });
    let recovered = raw_root
        .map(|root| RawInputs::recover(root, &job))
        .transpose()?;
    if let Some(raw) = pinned.or(recovered.as_ref()) {
        let digests = raw.for_job(&job)?;
        evidence["raw_sha256"] = serde_json::to_value(digests)?;
        evidence["raw_size"] = serde_json::to_value(raw.sizes(digests))?;
    }
    evidence["inventory_sha256"] = serde_json::to_value(hashes)?;
    evidence["file_summaries"] = Value::Array(summaries);
    evidence["effective_runtime"] = effective_runtime;
    // Keep the exact original documents, including legacy omissions and
    // precision-sensitive values. Typed deserialization may supply defaults.
    evidence["manifest"] = serde_json::from_slice(&manifest_bytes)?;
    evidence["resolved_job"] = serde_json::from_slice(&job_bytes)?;
    Ok(evidence)
}

fn validate_metadata(root: &Path, manifest: &DatasetManifest, job: &ProcessingJob) -> Result<()> {
    manifest.validate_streams()?;
    validate_processing_job_structure(job)?;
    if !matches!(manifest.protocol_version, 3..=5)
        || manifest.integrity_status != manifest.integrity_evaluation.status
        || !matches!(
            manifest.integrity_status,
            IntegrityStatus::Clean | IntegrityStatus::Degraded
        )
    {
        return Err(invalid("Unsupported or failed dataset manifest semantics").into());
    }
    if job.output.dataset_path != root
        || job.output.staging_path == root
        || job
            .output
            .staging_path
            .canonicalize()
            .is_ok_and(|staging| staging == root)
        || manifest.job_id != job.job_id.0
        || manifest.dataset_id != job.dataset_id.0
        || manifest.content_type != job.output.content_type
    {
        return Err(invalid("Dataset publication identity or destination mismatch").into());
    }
    let rows = manifest
        .files
        .iter()
        .try_fold(0u64, |sum, file| sum.checked_add(file.rows));
    if manifest.files_written != manifest.files.len() as u64
        || rows != Some(manifest.events_written)
        || manifest.start_timestamp_ns.is_none()
        || manifest.end_timestamp_ns.is_none()
        || manifest
            .files
            .iter()
            .filter_map(|file| file.start_timestamp_ns)
            .min()
            != manifest.start_timestamp_ns
        || manifest
            .files
            .iter()
            .filter_map(|file| file.end_timestamp_ns)
            .max()
            != manifest.end_timestamp_ns
    {
        return Err(invalid("Manifest inventory totals or coverage disagree").into());
    }
    let tasks: BTreeSet<_> = job.tasks.iter().map(|task| task.task_id.0).collect();
    if tasks.len() != job.tasks.len()
        || tasks.len() != manifest.source_tasks.len()
        || tasks != manifest.source_tasks.iter().copied().collect()
    {
        return Err(invalid("Committed task identities disagree with the manifest").into());
    }
    let namespace = manifest
        .instrument_namespace
        .as_deref()
        .filter(|n| !n.is_empty())
        .ok_or_else(|| invalid("Missing instrument namespace"))?;
    let submission = job.tasks[0].raw_schema[wire::SUBMISSION_SHA256].as_str();
    if job.tasks.iter().any(|task| {
        task.raw_schema
            .pointer(wire::INSTRUMENT_NAMESPACE)
            .and_then(Value::as_str)
            != Some(namespace)
            || task.raw_schema[wire::SUBMISSION_SHA256].as_str() != submission
    }) {
        return Err(invalid("Inconsistent namespace or submission identity").into());
    }
    Ok(())
}

fn parent(name: &str) -> &str {
    name.rsplit_once('/').map_or("", |(directory, _)| directory)
}

/// Spans and ranges have already been checked for ordering and overlap.
/// Binary search prevents scanning all interleaved rows once per part.
fn contributes(source: &SourceSpan, start: u64, end: u64) -> bool {
    if start >= end || source.start_row >= end || source.end_row <= start {
        return false;
    }
    if source.ranges.is_empty() {
        return source.start_row < source.end_row;
    }
    let index = source
        .ranges
        .partition_point(|range| range.end_row <= start);
    source
        .ranges
        .get(index)
        .is_some_and(|range| range.start_row < end)
}

/// File offsets are relative to a single stream. Interleaved sources can have
/// multiple disjoint ranges and a primary file may intersect several of them.
fn file_summaries(
    manifest: &DatasetManifest,
    job: &ProcessingJob,
    selected: &BTreeSet<&str>,
) -> Result<Vec<Value>> {
    let tasks: BTreeMap<_, _> = job
        .tasks
        .iter()
        .map(|task| (task.task_id.0, task))
        .collect();
    let streams: BTreeMap<_, _> = manifest
        .streams
        .iter()
        .map(|stream| (stream.directory.as_str(), stream))
        .collect();
    let mut files: Vec<_> = manifest.files.iter().collect();
    files.sort_unstable_by_key(|file| &file.path);
    let mut offsets = BTreeMap::new();
    let mut summaries = Vec::new();
    for file in files {
        let directory = parent(&file.path);
        let offset = offsets.entry(directory).or_insert(0u64);
        let start = *offset;
        *offset = start
            .checked_add(file.rows)
            .ok_or_else(|| invalid("Stream file row offset overflow"))?;
        if !selected.is_empty() && !selected.contains(file.path.as_str()) {
            continue;
        }
        let stream = streams.get(directory);
        let mut ids = BTreeSet::new();
        if let Some(stream) = stream {
            for source in &stream.sources {
                if contributes(source, start, *offset) {
                    ids.insert(source.task_id);
                }
            }
        } else if let Some(task) = file.path.strip_prefix("tasks/") {
            ids.insert(task.split('/').next().unwrap_or_default().parse()?);
        }
        let mut paths = BTreeSet::new();
        let mut memberships = Vec::new();
        let mut seen = HashSet::new();
        for id in &ids {
            let task = tasks
                .get(id)
                .ok_or_else(|| invalid(format!("Unknown source task {id} in {}", file.path)))?;
            if stream.is_some_and(|s| s.stream_id != task.stream_id.0) {
                return Err(
                    invalid("Resolved task and physical stream identifiers disagree").into(),
                );
            }
            paths.insert(
                task.input_path
                    .to_str()
                    .ok_or_else(|| invalid("Invalid task path"))?,
            );
            let instrument = &task.raw_schema[wire::SOURCE]["instrument"];
            let membership = json!({
                "stream_id": task.stream_id,
                "exchange": task.exchange,
                "instrument_id": task.instrument_id,
                "symbol": task.symbol,
                "instrument_type": instrument["instrument_type"],
                "market_category": instrument["market_category"],
                "start_timestamp_ns": file.start_timestamp_ns,
                "end_timestamp_ns": file.end_timestamp_ns,
            });
            if seen.insert(membership.clone()) {
                memberships.push(membership);
            }
        }
        let mut summary = serde_json::to_value(file)?;
        summary["summary_version"] = json!(1);
        summary["content_type"] = json!(manifest.content_type);
        summary["membership_scope"] = json!(if memberships.is_empty() {
            "unresolved"
        } else {
            "file"
        });
        summary["memberships"] = Value::Array(memberships);
        summary["integrity"] = json!(manifest.integrity_status);
        summary["integrity_scope"] = json!("publication");
        summary["contributing_dataset_ids"] = json!([]);
        summary["source_task_ids"] = json!(ids);
        summary["source_paths"] = json!(paths);
        summaries.push(summary);
    }
    Ok(summaries)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::historical::normalize::streams::RowRange;

    #[test]
    fn exact_contributing_sources_exclude_interleaved_holes_and_empty_spans() {
        let first = SourceSpan {
            task_id: 1,
            start_row: 0,
            end_row: 11,
            ranges: vec![
                RowRange {
                    start_row: 0,
                    end_row: 2,
                },
                RowRange {
                    start_row: 7,
                    end_row: 11,
                },
            ],
        };
        let second = SourceSpan {
            task_id: 2,
            start_row: 2,
            end_row: 7,
            ranges: vec![],
        };
        let empty = SourceSpan {
            task_id: 3,
            start_row: 2,
            end_row: 2,
            ranges: vec![],
        };
        let owners = |start, end| {
            [&first, &second, &empty]
                .into_iter()
                .filter(|s| contributes(s, start, end))
                .map(|s| s.task_id)
                .collect::<Vec<_>>()
        };
        assert_eq!(owners(0, 2), vec![1]);
        assert_eq!(owners(2, 7), vec![2]);
        assert_eq!(owners(7, 11), vec![1]);
        assert_eq!(owners(1, 8), vec![1, 2]);
        assert_eq!(owners(2, 2), Vec::<u64>::new());
    }
}
