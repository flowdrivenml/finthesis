//! Explicit, selected verification against fingerprints supplied by a caller.
//! No sidecar or unrelated primary files are required by this query.

use std::{
    collections::BTreeMap,
    fs::File,
    io::{self, Read},
    path::{Path, PathBuf},
};

use serde::Deserialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use super::checksums::{invalid, verify_entries};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Selection {
    schema_version: u32,
    root: PathBuf,
    pins: BTreeMap<String, String>,
}

pub fn verify(path: &Path) -> io::Result<Value> {
    const LIMIT: u64 = 32 * 1024 * 1024;
    let mut request = Vec::new();
    File::open(path)?
        .take(LIMIT + 1)
        .read_to_end(&mut request)?;
    if request.len() as u64 > LIMIT {
        return Err(invalid("Fingerprint selection exceeds 32 MiB"));
    }
    let Selection {
        schema_version,
        root,
        pins,
    } = serde_json::from_slice(&request)?;
    if schema_version != 1 || pins.is_empty() || pins.len() > 4096 {
        return Err(invalid(
            "Expected a version 1 selection of 1..4096 artifacts",
        ));
    }
    if root.canonicalize()?.as_os_str() != root.as_os_str() {
        return Err(invalid("Expected a canonical publication root"));
    }
    verify_entries(
        &root,
        pins.keys().map(|name| (name.clone(), None)),
        Some(&pins),
        false,
        None,
        BTreeMap::new(),
    )?;
    Ok(json!({
        "kind": "verified_fingerprints",
        "schema_version": 1,
        "request_sha256": crate::historical::normalize::hex_digest(Sha256::digest(request)),
        "artifacts_checked": pins.len(),
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{fs, os::unix::fs::symlink};

    #[test]
    fn only_selected_artifacts_and_their_exact_bytes_are_verified() -> io::Result<()> {
        let directory = tempfile::tempdir()?;
        let root = directory.path().canonicalize()?;
        let query = root.join("selection.json");
        let primary = root.join("part.parquet");
        let manifest = root.join("manifest.json");
        fs::write(&primary, b"one")?;
        fs::write(&manifest, b"{}")?;
        let pins = json!({
            "part.parquet": super::super::file_sha256(&primary)?,
            "manifest.json": super::super::file_sha256(&manifest)?,
        });
        let document = json!({"schema_version":1, "root":root, "pins":pins});
        fs::write(&query, serde_json::to_vec(&document)?)?;
        // A selected check does not need the publication-wide inventory.
        assert_eq!(verify(&query)?["artifacts_checked"], 2);
        fs::write(&primary, b"two")?;
        assert!(verify(&query).is_err());
        fs::write(&primary, b"one")?;
        fs::write(&manifest, b"[]")?;
        assert!(verify(&query).is_err());
        fs::remove_file(&manifest)?;
        assert!(verify(&query).is_err());
        fs::write(root.join("other"), b"{}")?;
        symlink(root.join("other"), &manifest)?;
        assert!(verify(&query).is_err());
        Ok(())
    }
    #[test]
    fn inventory_requires_both_provenance_files_and_all_auxiliary_checksums() -> io::Result<()> {
        use super::super::{file_sha256, seal_publication, verify_inventory};
        let directory = tempfile::tempdir()?;
        let root = directory.path();
        let names = [
            "processing-job.json",
            "processing-runtime.json",
            "processing-job.sha256",
            "processing-runtime.sha256",
            "primary.parquet",
            "aux.parquet",
            "manifest.json",
        ];
        for name in names {
            fs::write(root.join(name), b"fixture")?;
        }
        let entries = || names.map(|name| (name.to_owned(), Some(7)));
        let expected = seal_publication(root, names.map(PathBuf::from))?;
        let checked = verify_inventory(root, entries())?;
        assert_eq!(checked, expected);
        for name in [
            "processing-job.sha256",
            "processing-runtime.sha256",
            "aux.parquet",
        ] {
            assert_eq!(checked[name], file_sha256(&root.join(name))?);
            let mut incomplete = expected.clone();
            incomplete.remove(name);
            fs::write(
                root.join("publication-checksums.json"),
                serde_json::to_vec(&incomplete)?,
            )?;
            let error = verify_inventory(root, entries()).unwrap_err();
            assert!(error.to_string().contains("checksums"));
        }
        Ok(())
    }
}
