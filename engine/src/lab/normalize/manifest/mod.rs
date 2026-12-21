mod checksums;
pub(crate) use checksums::{Seal, seal, verify_sealed};
pub use checksums::{
    file_sha256, seal_publication, verify_artifacts, verify_inventory, write_publication_checksums,
};
mod builder;
mod discovery;
mod inspection;
mod models;
mod persistence;

pub use discovery::{inspect_auxiliary_files, inspect_parquet_files};
pub(crate) use inspection::inspect_parquet_file;

pub use models::{
    AuxiliaryFile, AuxiliaryFileKind, DATASET_MANIFEST_FILENAME, DATASET_MANIFEST_VERSION,
    DatasetFile, DatasetManifest,
};

mod validation;

mod positions;

mod raw;
pub use raw::RawInputs;
pub mod registration;
pub(crate) use registration::admission;
pub mod fingerprints;
