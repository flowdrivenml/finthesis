//! User-defined canonical schema normalization.
//!
//! Canonical schemas describe the payload of a canonical event; normalization
//! profiles map one provider's source records into that schema. The Engine
//! compiles both into a typed plan before reading records and publishes typed
//! Arrow/Parquet columns with authoritative publication evidence.

pub mod config;
pub mod decode;
pub mod executor;
pub mod plan;
pub mod writer;

pub use config::{CUSTOM_JOB_KIND, CUSTOM_PROTOCOL_VERSION, CustomJob, CustomJobResponse};
pub use executor::{execute_custom_job, execute_custom_job_response, verify_custom_publication};
pub use plan::CompiledPlan;

#[cfg(test)]
mod tests;
