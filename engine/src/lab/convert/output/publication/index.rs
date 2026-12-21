//! Engine evidence for converted output indexing. Fresh runs reuse the validation
//! and checksums from staging. Only explicit verification reopens payloads.
use super::{manifest::ConversionManifest, receipt::ConversionExecutionReceipt};
use crate::historical::{
    convert::{prepare_conversion_execution, progress::ConversionProgressReporter},
    job::ConvertJob,
    normalize::manifest::{self, Seal, verify_artifacts, verify_sealed},
};
use serde::de::DeserializeOwned;
use serde_json::{Value, json};
use std::{
    collections::BTreeSet,
    fs,
    path::{Path, PathBuf},
};

const METADATA: [&str; 3] = ["manifest.json", "execution.json", "conversion-runtime.json"];

fn checked(root: &Path, name: &Path) -> Result<PathBuf, String> {
    let path = root.join(name);
    if name.is_absolute()
        || name
            .components()
            .any(|c| !matches!(c, std::path::Component::Normal(_)))
        || !path.is_file()
        || path.canonicalize().ok() != Some(path.clone())
    {
        return Err(format!(
            "Missing or unsafe conversion artifact {}",
            path.display()
        ));
    }
    Ok(path)
}

fn read<T: DeserializeOwned>(root: &Path, name: &str) -> Result<T, String> {
    let path = checked(root, Path::new(name))?;
    let file = fs::File::open(&path).map_err(|error| error.to_string())?;
    serde_json::from_reader(file).map_err(|error| format!("Invalid {}: {error}", path.display()))
}

fn artifacts(manifest: &ConversionManifest) -> impl Iterator<Item = PathBuf> + '_ {
    METADATA
        .into_iter()
        .map(PathBuf::from)
        .chain(manifest.output.files.iter().map(|file| file.path.clone()))
}

pub(super) fn seal(
    root: &Path,
    manifest: &ConversionManifest,
) -> crate::shared::error::Result<Seal> {
    // Managed conversions retain the effective runtime. Low-level publication
    // callers without it keep their existing standalone output contract.
    if !root.join("conversion-runtime.json").is_file() {
        return Ok(Seal::default());
    }
    manifest::seal(root, artifacts(manifest)).map_err(|err| {
        crate::shared::error::FinThesisError::InvalidConfiguration(format!(
            "Cannot seal converted output: {err}"
        ))
    })
}

pub enum IndexMode {
    Published(super::publication::ConversionPublication),
    Recheck,
    Legacy,
}

/// Collect a successful publish result or independently recheck retained output
/// for work reuse and recovery. No database identities are interpreted here.
pub fn conversion_index(job: &ConvertJob, mode: IndexMode) -> Result<Value, String> {
    let root = &job.output.dataset_path;
    if root.with_extension("staging").exists() {
        return Err("Conversion staging directory still exists".into());
    }
    let manifest: ConversionManifest = read(root, "manifest.json")?;
    manifest.validate().map_err(|error| error.to_string())?;
    let receipt: ConversionExecutionReceipt = read(root, "execution.json")?;
    receipt.validate().map_err(|error| error.to_string())?;
    let runtime: Value = read(root, "conversion-runtime.json")?;
    let stats = &manifest.statistics;
    let out = &manifest.output;
    if runtime["job"] != json!(job)
        || runtime["runtime"] != json!({"workers": job.resources.workers, "parquet": job.parquet})
        || manifest.job_id != job.job_id
        || receipt.job_id != job.job_id
        || manifest.input.dataset_path != job.input_merge
        || manifest.input.merge_job_id != job.source.merge_job_id
        || json!(manifest.conversion) != json!(job.conversion)
        || receipt.events_read != manifest.input.events
        || receipt.events_written != stats.events_written
        || receipt.files_written != out.files_written
        || receipt.row_groups_written != out.row_groups
        || receipt.reference_updates != stats.reference_updates
        || receipt.identity_events != stats.identity
        || receipt.converted_events != stats.converted
        || receipt.unavailable_events != stats.unavailable
        || receipt.skipped_events != stats.skipped
        || json!(receipt.depth) != json!(stats.depth)
    {
        return Err(
            "Converted manifest, runtime and receipt disagree with the submitted job".into(),
        );
    }
    let entries = artifacts(&manifest).map(|name| (name.to_string_lossy().to_string(), None));
    let modern = !matches!(mode, IndexMode::Legacy);
    let mut pins = if let IndexMode::Published(published) = mode {
        verify_sealed(root, entries, &published.seal).map_err(|error| error.to_string())?
    } else {
        let prepared = prepare_conversion_execution(job).map_err(|error| error.to_string())?;
        prepared
            .verify_content(job, &ConversionProgressReporter::disabled())
            .map_err(|error| error.to_string())?;
        if prepared.source.events_written != manifest.input.events
            || json!(prepared.source.mode) != out.content_type
        {
            return Err("Converted output differs from the input merge".into());
        }
        let physical =
            super::manifest::discover_output_files(root).map_err(|error| error.to_string())?;
        if physical != out.files {
            return Err("Converted Parquet inventory disagrees with the manifest".into());
        }
        verify_artifacts(root, entries, !matches!(mode, IndexMode::Legacy), false)
            .map_err(|error| error.to_string())?
    };
    if modern {
        // The separate checksum inventory is also a retained managed artifact.
        let name = "publication-checksums.json";
        let digest = manifest::file_sha256(&checked(root, Path::new(name))?)
            .map_err(|error| error.to_string())?;
        pins.insert(name.into(), digest);
    }
    let mut summary = json!(out);
    summary
        .as_object_mut()
        .expect("output is an object")
        .remove("files");
    let bytes = out
        .files
        .iter()
        .try_fold(0u64, |sum, file| sum.checked_add(file.size_bytes))
        .ok_or("Conversion size overflow")?;
    let mut publication = json!({
        "manifest":root.join("manifest.json"),"manifest_document":manifest,
        "fingerprints":pins,"events":stats.events_written,"statistics":stats,
        "output":summary,"size_bytes":bytes,"events_read":receipt.events_read
    });
    let partitions = out
        .files
        .iter()
        .filter_map(|file| file.path.iter().next())
        .collect::<BTreeSet<_>>();
    if !partitions.is_empty()
        && partitions.iter().all(|name| {
            name.to_str()
                .and_then(|name| name.strip_prefix("partition-"))
                .is_some_and(|id| !id.is_empty() && id.bytes().all(|byte| byte.is_ascii_digit()))
        })
    {
        publication["materialized_partitions"] = json!(partitions.len());
    }
    Ok(json!({
        "operation":"convert","schema_version":1,"registration_version":1,
        "verified":true,"job_id":job.job_id,"job":job,
        "publication":publication
    }))
}
