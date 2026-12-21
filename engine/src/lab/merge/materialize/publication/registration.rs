//! Collect primary-file ownership in the existing physical validation pass.
//! Keep one index per source stream and one entry per distinct contribution,
//! never a list of observations or a copy of the merged timeline.
use crate::{
    historical::{
        config::wire,
        merge::{PhysicalMergeManifest, UnifiedMergeStream, UnifiedMergeStreamKind},
        normalize::manifest::{DatasetManifest, file_sha256, verify_inventory},
    },
    shared::error::{FinThesisError, Result},
};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet, HashMap},
    fs,
    path::Path,
};

fn invalid(error: impl std::fmt::Display) -> FinThesisError {
    FinThesisError::InvalidConfiguration(format!("merge registration: {error}"))
}

pub(crate) fn entries(
    manifest: &PhysicalMergeManifest,
    runtime: bool,
) -> impl Iterator<Item = (String, Option<u64>)> {
    [
        "manifest.json",
        "merge-job.json",
        "merge-input-checksums.json",
        "merge-partitions.json",
    ]
    .into_iter()
    .chain(runtime.then_some("merge-runtime.json"))
    .map(|name| (name.to_owned(), None))
    .chain(
        manifest
            .files
            .iter()
            .map(|file| (file.path.clone(), Some(file.size_bytes))),
    )
}

pub fn verify_merge_inventory(
    root: &Path,
    manifest: &PhysicalMergeManifest,
) -> Result<BTreeMap<String, String>> {
    let runtime = root.join("merge-runtime.json");
    verify_inventory(
        root,
        entries(manifest, runtime.exists() || runtime.is_symlink()),
    )
    .map_err(invalid)
}

type Stream = (u32, u64); // stable rank, publication
#[derive(Default)]
struct FileEvidence {
    observed: BTreeMap<Stream, (i64, i64)>,
    context: BTreeSet<u32>,
    // rank, publication, task, canonical file, reconstruction only
    parents: BTreeSet<(u32, u64, u64, usize, bool)>,
    // Zero-level book updates exist solely in the depth event index.
    indexed_events: BTreeSet<(u32, u64, u64, bool)>,
}
struct Task {
    rank: u32,
    start: u64,
    end: u64,
    files: std::ops::Range<usize>,
}
#[derive(Default)]
pub(crate) struct Registration {
    // Relative filename and exclusive end within the canonical stream.
    parts: Vec<(String, u64)>,
    tasks: HashMap<(u64, u64), Task>,
    files: Vec<FileEvidence>,
}

impl Registration {
    pub(crate) fn index(
        &mut self,
        input: &DatasetManifest,
        streams: &[UnifiedMergeStream],
    ) -> Result<()> {
        let dataset = input.dataset_id;
        let mut directories: BTreeMap<&str, Vec<_>> = BTreeMap::new();
        for part in &input.files {
            let (dir, _) = part
                .path
                .rsplit_once('/')
                .ok_or_else(|| invalid("missing input directory"))?;
            directories.entry(dir).or_default().push(part);
        }
        let ranks = streams
            .iter()
            .filter(|s| s.dataset_id == dataset)
            .map(|s| (s.stream_id.as_str(), s.stream_rank))
            .collect::<HashMap<_, _>>();
        for (dir, mut files) in directories {
            let stream = input.streams.iter().find(|s| s.directory == dir);
            let Some(rank) = stream.map_or_else(
                || ranks.values().next(),
                |s| ranks.get(s.stream_id.as_str()),
            ) else {
                continue;
            };
            files.sort_unstable_by_key(|file| &file.path);
            let start = self.parts.len();
            let mut end = 0u64;
            for part in files {
                end = end
                    .checked_add(part.rows)
                    .ok_or_else(|| invalid("canonical range overflow"))?;
                self.parts.push((part.path.clone(), end));
            }
            let mut add = |id: u64, first: u64, last: u64| -> Result<()> {
                let task = Task {
                    rank: *rank,
                    start: first,
                    end: last,
                    files: start..self.parts.len(),
                };
                if last > end || first > last || self.tasks.insert((dataset, id), task).is_some() {
                    return Err(invalid("ambiguous or invalid source ownership"));
                }
                Ok(())
            };
            if let Some(stream) = stream {
                for source in &stream.sources {
                    if !source.ranges.is_empty() {
                        return Err(invalid("unsupported disjoint canonical ranges"));
                    }
                    add(source.task_id, source.start_row, source.end_row)?;
                }
            } else if input.streams.is_empty() && ranks.len() == 1 {
                // Older task layouts use offsets relative to the task directory.
                let task = dir
                    .strip_prefix("tasks/task-")
                    .and_then(|d| d.split_once('/'))
                    .ok_or_else(|| invalid("invalid canonical task directory"))?
                    .0;
                add(task.parse().map_err(invalid)?, 0, end)?;
            } else {
                return Err(invalid("unowned canonical file"));
            }
        }
        Ok(())
    }

    pub(super) fn recover(manifest: &PhysicalMergeManifest, hashes: &[String]) -> Result<Self> {
        let mut result = Self::default();
        if manifest.input_datasets.len() != hashes.len() {
            return Err(invalid("input manifest count mismatch"));
        }
        for (source, expected) in manifest.input_datasets.iter().zip(hashes) {
            let path = Path::new(&source.dataset_path).join("manifest.json");
            if path.canonicalize().map_err(invalid)? != path || !path.is_file() {
                return Err(invalid("invalid input manifest path"));
            }
            let bytes = fs::read(path).map_err(invalid)?;
            if &crate::historical::normalize::hex_digest(Sha256::digest(&bytes)) != expected {
                return Err(invalid("input manifest changed"));
            }
            let input: DatasetManifest = serde_json::from_slice(&bytes).map_err(invalid)?;
            if input.dataset_id != source.dataset_id {
                return Err(invalid("input publication identity mismatch"));
            }
            result.index(&input, &manifest.streams)?;
        }
        Ok(result)
    }

    pub(crate) fn begin_file(&mut self) {
        self.files.push(FileEvidence::default());
    }

    pub(crate) fn observe(
        &mut self,
        stream: Stream,
        task_id: u64,
        offset: u64,
        count: u64,
        timestamp: i64,
        context: bool,
    ) -> Result<()> {
        let (rank, dataset) = stream;
        let task = self
            .tasks
            .get(&(dataset, task_id))
            .ok_or_else(|| invalid("unknown canonical task"))?;
        let first = task
            .start
            .checked_add(offset)
            .ok_or_else(|| invalid("canonical offset overflow"))?;
        let last = first
            .checked_add(count)
            .filter(|end| *end <= task.end)
            .ok_or_else(|| invalid("canonical span out of bounds"))?;
        if task.rank != rank {
            return Err(invalid("stream rank disagrees with source task"));
        }
        let file = self.files.last_mut().expect("begin_file before validation");
        if context {
            file.context.insert(rank);
        } else {
            let (lo, hi) = file
                .observed
                .entry(stream)
                .or_insert((timestamp, timestamp));
            *lo = (*lo).min(timestamp);
            *hi = (*hi).max(timestamp);
        }
        if count == 0 {
            file.indexed_events
                .insert((rank, dataset, task_id, context));
            return Ok(());
        }
        let mut part = task.files.start
            + self.parts[task.files.clone()].partition_point(|(_, end)| *end <= first);
        let mut row = first;
        while row < last {
            file.parents.insert((rank, dataset, task_id, part, context));
            row = self.parts[part].1;
            part += 1;
        }
        Ok(())
    }

    pub(crate) fn evidence(
        self,
        root: &Path,
        manifest: &PhysicalMergeManifest,
        inventory: BTreeMap<String, String>,
        hashes: &[String],
    ) -> Result<Value> {
        if manifest.files.len() != self.files.len() {
            return Err(invalid("missing physical file evidence"));
        }
        let streams = manifest
            .streams
            .iter()
            .map(|s| ((s.stream_rank, s.dataset_id), s))
            .collect::<HashMap<_, _>>();
        let mut summaries = Vec::with_capacity(self.files.len());
        let mut bytes = 0u64;
        for (entry, details) in manifest.files.iter().zip(self.files) {
            bytes = bytes
                .checked_add(entry.size_bytes)
                .ok_or_else(|| invalid("byte count overflow"))?;
            let mut members = Vec::new();
            let mut kinds = BTreeSet::new();
            for ((rank, dataset), (lo, hi)) in details.observed {
                let stream = streams
                    .get(&(rank, dataset))
                    .ok_or_else(|| invalid("unlisted stream"))?;
                kinds.insert(match stream.kind {
                    UnifiedMergeStreamKind::Trade => "trades",
                    UnifiedMergeStreamKind::Depth => "depth",
                });
                members.push(json!({"stream_id":stream.stream_id,"stream_rank":rank,
                    "source_publication_id":dataset.to_string(),"kind":stream.kind,"exchange":stream.exchange,
                    "symbol":stream.symbol,"instrument_id":stream.instrument_id,
                    "start_timestamp_ns":lo,"end_timestamp_ns":hi}));
            }
            let mut lineage = Vec::new();
            for (rank, dataset, task, part, context) in details.parents {
                lineage.push(json!({
                    "stream_rank":rank,
                    "source_publication_id":dataset.to_string(),
                    "task_id":task,
                    "primary_file":self.parts[part].0,
                    "reconstruction_only":context,
                }));
            }
            for (rank, dataset, task, context) in details.indexed_events {
                let source = &self.tasks[&(dataset, task)];
                let (dir, _) = self.parts[source.files.start]
                    .0
                    .rsplit_once('/')
                    .ok_or_else(|| invalid("missing event index directory"))?;
                lineage.push(json!({
                    "stream_rank":rank,
                    "source_publication_id":dataset.to_string(),
                    "task_id":task,
                    "primary_file":null,
                    "event_index":format!("{dir}/events.parquet"),
                    "reconstruction_only":context,
                }));
            }
            let mut item = serde_json::to_value(entry).map_err(invalid)?;
            item["summary_version"] = json!(1);
            item["content_type"] = if kinds.len() == 1 {
                json!(kinds.first())
            } else {
                json!(manifest.mode)
            };
            item["membership_scope"] = json!(if members.is_empty() {
                "unresolved"
            } else {
                "file"
            });
            item["memberships"] = Value::Array(members);
            item["reconstruction_stream_ranks"] = json!(details.context);
            item["lineage"] = Value::Array(lineage);
            item["integrity"] = json!("physical_validation");
            item["integrity_scope"] = json!("publication");
            item["source_paths"] = json!([]);
            summaries.push(item);
        }
        let metadata = |name: &str| -> Result<Value> {
            serde_json::from_slice(&fs::read(root.join(name)).map_err(invalid)?).map_err(invalid)
        };
        let runtime = if inventory.contains_key("merge-runtime.json") {
            metadata("merge-runtime.json")?
        } else {
            Value::Null
        };
        let sidecar = file_sha256(&root.join("publication-checksums.json")).map_err(invalid)?;
        Ok(json!({
            "registration_version":1,"schema_version":1,"verified":true,"operation":"merge",
            "instrument_namespace":wire::MERGE_IDENTITY,"content_type":manifest.mode,
            "path":root,"manifest_path":root.join("manifest.json"),"engine_dataset_id":manifest.job_id.to_string(),
            "manifest_sha256":inventory["manifest.json"],"processing_job_sha256":inventory["merge-job.json"],
            "publication_checksums_sha256":sidecar,"manifest":metadata("manifest.json")?,
            "resolved_job":metadata("merge-job.json")?,"effective_runtime":runtime,
            "inventory_sha256":inventory,"bytes_written":bytes,"input_manifest_sha256":hashes,
            "file_summaries":summaries
        }))
    }
}
