//! User-defined canonical schema normalization, inspection and merging.
//!
//! Canonical schemas describe the payload of a canonical event; normalization
//! profiles map one provider's source records into that schema. The Engine
//! compiles both into a typed plan before reading records, streams the source
//! exactly once, publishes typed Arrow/Parquet columns atomically and verifies
//! the committed publication once to produce authoritative evidence.

pub mod config;
pub mod decode;
pub mod executor;
pub mod inspect;
pub mod integrity;
pub mod manifest;
pub mod merge;
pub mod plan;
pub mod run;
pub mod verify;
pub mod writer;

pub use config::{CUSTOM_JOB_KIND, CUSTOM_PROTOCOL_VERSION, CustomJob, CustomJobResponse};
pub use executor::recording_inspection_response;
pub use merge::{CanonicalMergeJob, execute_canonical_merge, execute_canonical_merge_response};
pub use plan::CompiledPlan;
pub use run::{execute_custom_job, execute_custom_job_response};
pub use verify::verify_custom_publication;

#[cfg(test)]
mod tests;
