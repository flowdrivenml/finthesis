//! An archive fingerprint is over its original container bytes. Decoders may
//! seek, reopen individual members, or stop before the trailer, so their decoded
//! byte streams cannot serve as physical archive digests.
use super::checksums::{Stamp, file_sha256, invalid};
use crate::historical::{config::PreparedBatch, job::ProcessingJob};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::File,
    io::{self, BufReader},
    path::{Path, PathBuf},
};

type Digests = BTreeMap<PathBuf, String>;

pub struct RawInputs {
    root: PathBuf,
    files: BTreeMap<PathBuf, (Stamp, String)>,
    jobs: BTreeMap<String, Digests>,
}

impl RawInputs {
    fn new(raw_root: &Path) -> io::Result<Self> {
        if !raw_root.is_absolute() || !raw_root.is_dir() {
            return Err(invalid("Expected an absolute managed raw root"));
        }
        Ok(Self {
            root: raw_root.canonicalize()?,
            files: BTreeMap::new(),
            jobs: BTreeMap::new(),
        })
    }

    fn bind(&mut self, job_id: u64, paths: BTreeSet<PathBuf>) -> io::Result<()> {
        let mut digests = Digests::new();
        for path in paths {
            if !path.starts_with(&self.root) || path.canonicalize()?.as_os_str() != path.as_os_str()
            {
                return Err(invalid(format!(
                    "Unsafe or unmanaged raw archive: {}",
                    path.display()
                )));
            }
            if !self.files.contains_key(&path) {
                let stamp = Stamp::read(&path)?;
                let digest = file_sha256(&path)?;
                stamp.unchanged(&path)?;
                self.files.insert(path.clone(), (stamp, digest));
            }
            digests.insert(path.clone(), self.files[&path].1.clone());
        }
        if self.jobs.insert(job_id.to_string(), digests).is_some() {
            return Err(invalid("Duplicate raw input job identity"));
        }
        Ok(())
    }

    /// Check once per distinct physical source before discovery or processing.
    pub fn verify(
        batch: &PreparedBatch,
        project: &Path,
        raw_root: &Path,
        pins: &Path,
    ) -> io::Result<Self> {
        let expected: BTreeMap<String, Digests> =
            serde_json::from_reader(BufReader::new(File::open(pins)?))?;
        let mut raw = Self::new(raw_root)?;
        for job in &batch.jobs {
            let paths: BTreeSet<_> = job
                .tasks
                .iter()
                .map(|task| project.join(&task.input_path))
                .collect();
            if !expected
                .get(&job.job_id.0.to_string())
                .is_some_and(|submitted| submitted.keys().eq(paths.iter()))
            {
                return Err(invalid(
                    "Submitted raw archive paths differ from registry pins",
                ));
            }
            raw.bind(job.job_id.0, paths)?;
        }
        if raw.jobs != expected {
            return Err(invalid(
                "Submitted raw archive paths or SHA-256 fingerprints differ from registry pins",
            ));
        }
        Ok(raw)
    }

    pub fn check_unchanged(&self) -> io::Result<()> {
        for (path, (stamp, _)) in &self.files {
            if path.canonicalize()?.as_os_str() != path.as_os_str() {
                return Err(invalid(format!(
                    "Managed raw archive moved: {}",
                    path.display()
                )));
            }
            stamp.unchanged(path)?;
        }
        Ok(())
    }

    pub(super) fn sizes<'a>(&self, paths: &'a Digests) -> BTreeMap<&'a PathBuf, u64> {
        paths
            .keys()
            .map(|path| (path, self.files[path].0.len))
            .collect()
    }

    pub(super) fn for_job(&self, job: &ProcessingJob) -> io::Result<&Digests> {
        let digests = self
            .jobs
            .get(&job.job_id.0.to_string())
            .ok_or_else(|| invalid("Missing job in verified raw inputs"))?;
        let resolved: BTreeSet<_> = job.tasks.iter().map(|task| &task.input_path).collect();
        if !resolved.into_iter().eq(digests.keys()) {
            return Err(invalid(
                "Committed task paths differ from verified raw inputs",
            ));
        }
        Ok(digests)
    }

    /// Standalone recovery is explicit. Dataset inspection never opens raw files.
    pub(super) fn recover(raw_root: &Path, job: &ProcessingJob) -> io::Result<Self> {
        let mut raw = Self::new(raw_root)?;
        raw.bind(
            job.job_id.0,
            job.tasks
                .iter()
                .map(|task| task.input_path.clone())
                .collect(),
        )?;
        raw.check_unchanged()?;
        Ok(raw)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn a_replaced_raw_archive_cannot_inherit_the_verified_identity() -> io::Result<()> {
        let temporary = tempfile::tempdir()?;
        let root = temporary.path().canonicalize()?;
        let source = root.join("source");
        fs::write(&source, b"immutable")?;
        let mut raw = RawInputs::new(&root)?;
        for job in [1, 2] {
            raw.bind(job, BTreeSet::from([source.clone()]))?;
        }
        assert_eq!(raw.files.len(), 1);
        raw.check_unchanged()?;
        let replacement = root.join("replacement");
        fs::write(&replacement, b"immutable")?;
        fs::rename(replacement, &source)?;
        assert!(raw.check_unchanged().is_err());
        Ok(())
    }
}
