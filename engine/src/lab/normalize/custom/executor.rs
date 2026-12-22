//! Command facade for custom canonical recording inspection.
//!
//! Normalization and merge execution live in `run` and `merge`; the binary
//! calls their response entry points directly.

use crate::historical::normalize::custom::inspect::{RecordingInspectRequest, inspect_recording};

/// Inspect one recording and return a versioned JSON response envelope.
pub fn recording_inspection_response(request: &RecordingInspectRequest) -> String {
    match inspect_recording(request) {
        Ok(evidence) => serde_json::json!({
            "schema_version": 1,
            "kind": "canonical_recording_inspection",
            "valid": true,
            "evidence": evidence,
        })
        .to_string(),
        Err(error) => serde_json::json!({
            "schema_version": 1,
            "kind": "canonical_recording_inspection",
            "valid": false,
            "error": {"message": error.to_string()},
        })
        .to_string(),
    }
}
