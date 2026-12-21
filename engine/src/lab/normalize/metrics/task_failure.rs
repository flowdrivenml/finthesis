//! One bounded structured error per task, carried by the existing streamed report.
use crate::{
    historical::job::{ProcessingJob, WorkTask},
    shared::error::FinThesisError,
};
use serde::{Deserialize, Serialize};
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct TaskFailure {
    pub job_id: u64,
    pub task_id: u64,
    pub instrument_id: i64,
    pub stream_id: String,
    pub physical_source: String,
    pub archive_member: Option<String>,
    pub stage: String,
    pub typed_cause: String,
    pub message: String,
    pub stopped_by_another_failure: bool,
    pub details: Option<serde_json::Value>,
}
impl TaskFailure {
    pub fn new(job: &ProcessingJob, task: &WorkTask, error: &FinThesisError) -> Self {
        let mut stage = "source processing";
        let mut cause = error;
        let mut reconciliation = None;
        loop {
            match cause {
                FinThesisError::StreamFailure {
                    stage: s, source, ..
                } => {
                    stage = s;
                    cause = source;
                }
                FinThesisError::ReportPersistence { processing, .. } => cause = processing,
                FinThesisError::ReconciliationFailure { source, details } => {
                    reconciliation = Some(details.as_ref().clone());
                    cause = source;
                }
                _ => break,
            }
        }
        let (typed, details) = match cause {
            FinThesisError::TradeIdentityViolation {
                source_index,
                previous_source_index,
                ..
            } => (
                "trade_identity",
                Some(
                    serde_json::json!({"source_index":source_index,"previous_source_index":previous_source_index}),
                ),
            ),
            FinThesisError::NotAttempted { .. } => ("not_attempted", None),
            FinThesisError::ResourceLimit(e) => (
                "resource_limit",
                Some(
                    serde_json::json!({"resource":e.resource,"permitted":e.permitted,"requested":e.requested,"stage":e.stage,"scope":e.scope}),
                ),
            ),
            FinThesisError::RecordIntegrity { category, .. } => (
                "record_integrity",
                Some(serde_json::json!({"category":category})),
            ),
            FinThesisError::SourceOpen { .. } => ("source_open", None),
            FinThesisError::SourceRead { .. } => ("source_read", None),
            FinThesisError::ArchiveOpen { .. } => ("archive_container", None),
            FinThesisError::ArchiveMemberNotFound { .. } => ("archive_member_not_found", None),
            FinThesisError::AmbiguousArchiveMembers { .. } => ("ambiguous_archive_members", None),
            FinThesisError::InvalidConfiguration(_) => ("configuration_or_reconciliation", None),
            FinThesisError::InvalidCanonical(_) => ("canonical_validation", None),
            _ => ("processing", None),
        };
        let typed = if reconciliation.is_some() && typed == "configuration_or_reconciliation" {
            "trade_reconciliation"
        } else {
            typed
        };
        let details = match (details, reconciliation) {
            (Some(mut cause), Some(context)) => {
                if let Some(object) = cause.as_object_mut() {
                    object.insert("reconciliation".into(), context);
                }
                Some(cause)
            }
            (None, Some(context)) => Some(serde_json::json!({"reconciliation":context})),
            (details, None) => details,
        };
        let stage = match cause {
            FinThesisError::ResourceLimit(e) => e.stage,
            FinThesisError::NotAttempted { .. } => "not_attempted",
            _ => stage,
        };
        Self {
            job_id: job.job_id.0,
            task_id: task.task_id.0,
            instrument_id: task.instrument_id,
            stream_id: task.stream_id.0.clone(),
            physical_source: task.input_path.to_string_lossy().into_owned(),
            archive_member: task.archive_member.clone(),
            stage: stage.into(),
            typed_cause: typed.into(),
            message: error.to_string().chars().take(1024).collect(),
            stopped_by_another_failure: matches!(cause, FinThesisError::NotAttempted { .. }),
            details,
        }
    }
}
