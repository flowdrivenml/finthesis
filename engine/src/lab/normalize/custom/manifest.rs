//! Manifest and evidence documents for custom canonical publications, plus
//! staging publication helpers.

use std::{
    fs,
    path::{Path, PathBuf},
};

use serde::{Deserialize, Serialize};
use serde_json::json;

use crate::shared::error::{FinThesisError, Result};

pub const CUSTOM_MANIFEST_PROTOCOL_VERSION: u32 = 5;
pub const CUSTOM_MANIFEST_KIND: &str = "canonical_custom";
pub const CUSTOM_MERGE_KIND: &str = "canonical_custom_merge";
pub const CUSTOM_CONTENT_TYPE: &str = "custom";

fn invalid(message: impl Into<String>) -> FinThesisError {
    FinThesisError::InvalidConfiguration(message.into())
}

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

/// One output stream. `instrument` is present for merge publications, where
/// each input contributes its own stream and instrument identity.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ManifestStream {
    pub stream_id: String,
    pub directory: String,
    pub sources: Vec<ManifestSpan>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub instrument: Option<serde_json::Value>,
    /// Exact rows of this stream in the publication. Required when a
    /// publication declares more than one stream.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub rows: Option<u64>,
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

/// The single recording consumed by a normalization publication.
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

/// One stream identity contributed by a merge input publication.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ManifestMergeStream {
    pub stream_id: String,
    #[serde(default)]
    pub instrument: serde_json::Value,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub rows: Option<u64>,
}

/// One upstream publication identity retained across nested merges.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ManifestSourcePublication {
    pub path: String,
    pub manifest_sha256: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub dataset_id: Option<u64>,
}

/// One committed publication consumed by a homogeneous merge.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ManifestMergeInput {
    pub path: String,
    pub manifest_sha256: String,
    pub rows: u64,
    /// Registry dataset identifier echoed from the merge job, when known.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub dataset_id: Option<u64>,
    /// First stream identity retained for compatibility with earlier manifests.
    #[serde(default)]
    pub stream_id: String,
    /// First stream instrument retained for compatibility with earlier manifests.
    #[serde(default)]
    pub instrument: serde_json::Value,
    /// Every stream identity contributed by this input publication.
    #[serde(default)]
    pub streams: Vec<ManifestMergeStream>,
    /// Original recordings retained across nested merges.
    #[serde(default)]
    pub recordings: Vec<ManifestInput>,
    /// Direct and transitive upstream publication identities.
    #[serde(default)]
    pub source_publications: Vec<ManifestSourcePublication>,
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
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub normalization_profile: Option<ManifestProfile>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub instrument_namespace: Option<String>,
    #[serde(default)]
    pub resolved_instruments: Vec<serde_json::Value>,
    pub streams: Vec<ManifestStream>,
    #[serde(default)]
    pub source_tasks: Vec<u64>,
    pub files: Vec<ManifestFile>,
    pub events_written: u64,
    pub files_written: u64,
    pub start_timestamp_ns: Option<i64>,
    pub end_timestamp_ns: Option<i64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub input: Option<ManifestInput>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub merge_inputs: Vec<ManifestMergeInput>,
    pub integrity_status: String,
    pub integrity_evaluation: serde_json::Value,
    pub processing_metrics: serde_json::Value,
}

impl CustomManifest {
    pub fn kind(&self) -> Result<ManifestKind> {
        match self.dataset_kind.as_str() {
            CUSTOM_MANIFEST_KIND if self.input.is_some() => Ok(ManifestKind::Normalize),
            CUSTOM_MERGE_KIND if !self.merge_inputs.is_empty() => Ok(ManifestKind::Merge),
            other => Err(invalid(format!(
                "manifest dataset_kind {other:?} is not a supported custom canonical publication"
            ))),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ManifestKind {
    Normalize,
    Merge,
}

/// Container code used in manifests and evidence.
pub fn container_code(container: crate::shared::io::container::SourceContainer) -> &'static str {
    match container {
        crate::shared::io::container::SourceContainer::Plain => "plain",
        crate::shared::io::container::SourceContainer::Gzip => "gzip",
        crate::shared::io::container::SourceContainer::Zip => "zip",
        crate::shared::io::container::SourceContainer::TarGzip => "tar_gzip",
    }
}

pub fn sha256_bytes(bytes: &[u8]) -> String {
    use sha2::{Digest, Sha256};
    let digest = Sha256::digest(bytes);
    let mut text = String::with_capacity(digest.len() * 2);
    for byte in digest {
        text.push_str(&format!("{byte:02x}"));
    }
    text
}

/// An owned working directory removed on drop unless explicitly disarmed.
///
/// Used for staging and scratch directories so every failure path cleans up
/// exactly the directory this operation created, never a pre-existing one.
pub struct OwnedDirectory {
    path: PathBuf,
    armed: bool,
}

impl OwnedDirectory {
    /// Create the directory, rejecting any pre-existing path or symlink.
    pub fn create(path: &Path, label: &str) -> Result<Self> {
        if path.exists() || path.is_symlink() {
            return Err(invalid(format!(
                "{label} directory already exists: {}",
                path.display()
            )));
        }
        fs::create_dir(path).map_err(|error| {
            invalid(format!(
                "failed to create {label} directory {}: {error}",
                path.display()
            ))
        })?;
        Ok(Self {
            path: path.to_path_buf(),
            armed: true,
        })
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    /// Keep the directory after a successful atomic publication.
    pub fn disarm(&mut self) {
        self.armed = false;
    }
}

impl Drop for OwnedDirectory {
    fn drop(&mut self) {
        if self.armed {
            let _ = fs::remove_dir_all(&self.path);
        }
    }
}

/// Write the manifest, fsync every artifact and atomically rename staging to
/// the committed dataset directory.
pub fn write_manifest_and_publish(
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

/// Canonical manifest path of a publication root.
pub fn manifest_path(root: &Path) -> PathBuf {
    root.join("manifest.json")
}

/// Structured stream identity used in registration evidence.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PublicationStream {
    pub exchange: String,
    pub instrument_id: i64,
    pub symbol: String,
    pub stream_id: String,
}

/// Read and validate the committed manifest, returning the parsed document
/// together with the exact bytes hashed for evidence.
pub fn read_committed_manifest(root: &Path) -> Result<(CustomManifest, Vec<u8>, PathBuf)> {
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
    Ok((manifest, manifest_bytes, root))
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
    if manifest.content_type != CUSTOM_CONTENT_TYPE {
        return Err(invalid(
            "manifest content_type is not a custom canonical publication",
        ));
    }
    manifest.kind()?;
    if manifest.files.is_empty() {
        return Err(invalid("manifest declares no physical files"));
    }
    Ok(())
}

/// Per-input merge lineage echoed into registration evidence.
pub fn merge_inputs_evidence(manifest: &CustomManifest) -> Vec<serde_json::Value> {
    manifest
        .merge_inputs
        .iter()
        .map(|input| {
            json!({
                "path": input.path,
                "manifest_sha256": input.manifest_sha256,
                "rows": input.rows,
                "dataset_id": input.dataset_id,
                "stream_id": input.stream_id,
                "instrument": input.instrument,
                "streams": input.streams,
                "recordings": input.recordings,
                "source_publications": input.source_publications,
            })
        })
        .collect()
}
