//! Seal staged artifacts once. Recovery rechecks the on-disk publication.
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::{self, File},
    io::{self, Read, Write},
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::{Path, PathBuf},
};

use sha2::{Digest, Sha256};

pub(super) fn invalid(message: impl Into<String>) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message.into())
}

pub fn file_sha256(path: &Path) -> io::Result<String> {
    hash_file(&mut File::open(path)?)
}

fn hash_file(file: &mut File) -> io::Result<String> {
    let mut digest = Sha256::new();
    let mut buffer = vec![0; 1024 * 1024];
    loop {
        let read = file.read(&mut buffer)?;
        if read == 0 {
            break;
        }
        digest.update(&buffer[..read]);
    }
    Ok(crate::historical::normalize::hex_digest(digest.finalize()))
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub(super) struct Stamp {
    dev: u64,
    inode: u64,
    pub(super) len: u64,
    mtime: (i64, i64),
    ctime: (i64, i64),
}

impl Stamp {
    pub(super) fn identity(&self) -> [u64; 2] {
        [self.dev, self.inode]
    }

    pub(super) fn read(path: &Path) -> io::Result<Self> {
        let info = path.symlink_metadata()?;
        if !info.is_file() {
            return Err(invalid(format!(
                "Expected regular file: {}",
                path.display()
            )));
        }
        Ok(Self {
            dev: info.dev(),
            inode: info.ino(),
            len: info.len(),
            mtime: (info.mtime(), info.mtime_nsec()),
            ctime: (info.ctime(), info.ctime_nsec()),
        })
    }

    pub(super) fn unchanged(&self, path: &Path) -> io::Result<()> {
        if self != &Self::read(path)? {
            return Err(invalid(format!(
                "File changed during verification: {}",
                path.display()
            )));
        }
        Ok(())
    }
}

/// Ephemeral commit identity. Never trust a checksum read back from disk in
/// place of the digest actually computed by this process.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub(crate) struct Seal {
    pub(super) hashes: BTreeMap<String, String>,
    stamps: BTreeMap<String, Stamp>,
}

pub fn write_publication_checksums(
    staging: &Path,
    names: impl IntoIterator<Item = PathBuf>,
) -> io::Result<()> {
    seal_publication(staging, names).map(drop)
}

pub fn seal_publication(
    staging: &Path,
    names: impl IntoIterator<Item = PathBuf>,
) -> io::Result<BTreeMap<String, String>> {
    Ok(seal(staging, names)?.hashes)
}

pub(crate) fn seal(staging: &Path, names: impl IntoIterator<Item = PathBuf>) -> io::Result<Seal> {
    let mut directories = BTreeSet::new();
    let mut sealed = Seal::default();
    for name in names {
        let name = name
            .to_str()
            .ok_or_else(|| invalid("non-UTF8 inventory name"))?;
        validate_name(name)?;
        let path = staging.join(name);
        let stamp = Stamp::read(&path)?;
        let mut file = File::open(&path)?;
        if sealed
            .hashes
            .insert(name.into(), hash_file(&mut file)?)
            .is_some()
        {
            return Err(invalid(format!("Duplicate inventory path: {name}")));
        }
        file.sync_all()?;
        stamp.unchanged(&path)?;
        sealed.stamps.insert(name.into(), stamp);
        directories.extend(
            path.ancestors()
                .skip(1)
                .take_while(|dir| dir.starts_with(staging))
                .map(Path::to_path_buf),
        );
    }
    let sidecar = staging.join("publication-checksums.json");
    match sidecar.symlink_metadata() {
        Ok(info) if info.is_file() && info.nlink() == 1 => {}
        Ok(_) => return Err(invalid("Expected regular publication checksum file")),
        Err(error) if error.kind() == io::ErrorKind::NotFound => {}
        Err(error) => return Err(error),
    }
    let mut output = File::options()
        .write(true)
        .truncate(true)
        .create(true)
        .custom_flags(libc::O_NOFOLLOW)
        .open(sidecar)?;
    serde_json::to_writer(&mut output, &sealed.hashes)?;
    output.write_all(b"\n")?;
    output.sync_all()?;
    for directory in directories.iter().rev() {
        File::open(directory)?.sync_all()?;
    }
    Ok(sealed)
}

pub(super) fn validate_name(name: &str) -> io::Result<()> {
    if name.contains('\\') || name.split('/').any(|part| matches!(part, "" | "." | "..")) {
        return Err(invalid(format!("Unsafe publication path: {name}")));
    }
    Ok(())
}

pub(super) fn artifact(root: &Path, name: &str) -> io::Result<PathBuf> {
    validate_name(name)?;
    let path = root.join(name);
    if path.canonicalize()?.as_os_str() != path.as_os_str() || !path.is_file() {
        return Err(invalid(format!("Unsafe publication artifact: {name}")));
    }
    Ok(path)
}

pub(super) fn sidecar(root: &Path, required: bool) -> io::Result<Option<BTreeMap<String, String>>> {
    const NAME: &str = "publication-checksums.json";
    match root.join(NAME).symlink_metadata() {
        Err(err) if !required && err.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(err) => Err(err),
        Ok(_) => Ok(Some(serde_json::from_slice(&fs::read(artifact(
            root, NAME,
        )?)?)?)),
    }
}

pub fn verify_inventory(
    root: &Path,
    entries: impl IntoIterator<Item = (String, Option<u64>)>,
) -> io::Result<BTreeMap<String, String>> {
    verify_artifacts(root, entries, true, false)
}

pub fn verify_artifacts(
    root: &Path,
    entries: impl IntoIterator<Item = (String, Option<u64>)>,
    require_sidecar: bool,
    selected: bool,
) -> io::Result<BTreeMap<String, String>> {
    if root.is_symlink() {
        return Err(invalid("Dataset root must not be a symlink"));
    }
    let root = root.canonicalize()?;
    let stored = sidecar(&root, require_sidecar)?;
    verify_entries(
        &root,
        entries,
        stored.as_ref(),
        selected,
        None,
        BTreeMap::new(),
    )
}

/// Metadata hashes are computed on the same buffers as the parsed documents.
/// Payload hashes may only be reused from an in-process seal, never a receipt.
pub(super) fn verify_entries(
    root: &Path,
    entries: impl IntoIterator<Item = (String, Option<u64>)>,
    stored: Option<&BTreeMap<String, String>>,
    selected: bool,
    sealed: Option<&Seal>,
    mut hashes: BTreeMap<String, String>,
) -> io::Result<BTreeMap<String, String>> {
    for (name, size) in entries {
        let path = artifact(root, &name)?;
        let stamp = Stamp::read(&path)?;
        if size.is_some_and(|size| stamp.len != size) {
            return Err(invalid(format!("Committed file size changed: {name}")));
        }
        let digest = if let Some(sealed) = sealed {
            if sealed.stamps.get(&name) != Some(&stamp) {
                return Err(invalid(format!("Committed artifact changed: {name}")));
            }
            sealed.hashes[&name].clone()
        } else {
            let hash = file_sha256(&path)?;
            stamp.unchanged(&path)?;
            hash
        };
        if hashes.insert(name.clone(), digest).is_some() {
            return Err(invalid(format!(
                "Duplicate manifest inventory path: {name}"
            )));
        }
    }
    if stored.is_some_and(|stored| {
        (!selected && hashes.len() != stored.len())
            || hashes
                .iter()
                .any(|(name, digest)| stored.get(name) != Some(digest))
    }) || sealed.is_some_and(|seal| seal.hashes != hashes)
    {
        return Err(invalid(
            "Publication checksums are missing or disagree with the output",
        ));
    }
    Ok(hashes)
}

pub(crate) fn verify_sealed(
    root: &Path,
    entries: impl IntoIterator<Item = (String, Option<u64>)>,
    sealed: &Seal,
) -> io::Result<BTreeMap<String, String>> {
    if root.is_symlink() {
        return Err(invalid("Dataset root must not be a symlink"));
    }
    let root = root.canonicalize()?;
    let stored = sidecar(&root, true)?;
    verify_entries(
        &root,
        entries,
        stored.as_ref(),
        false,
        Some(sealed),
        BTreeMap::new(),
    )
}
