//! Integrity observation recording for custom canonical normalization.
//!
//! Reuses the shared integrity infrastructure (`ScopedIntegrityMetrics`,
//! `IntegrityObservationTrace` and `evaluate_integrity_policy`) so custom jobs
//! support the same threshold and event-time windowed policies, and produce
//! the same violation report shape, as built-in trade and depth processing.

use crate::{
    historical::{
        job::IntegrityPolicy,
        normalize::metrics::{
            IntegrityCategory, IntegrityScope, ScopedIntegrityMetrics, evaluate_integrity_policy,
        },
    },
    shared::{
        error::{FinThesisError, Result},
        validation::IntegrityObservationTrace,
    },
};

pub struct IntegrityRecorder {
    scope: IntegrityScope,
    pub metrics: ScopedIntegrityMetrics,
    diagnostics: Vec<serde_json::Value>,
}

impl IntegrityRecorder {
    pub fn new(source_file: &str, stream_id: &str) -> Self {
        Self {
            scope: IntegrityScope {
                task_id: 1,
                stream_id: stream_id.to_owned(),
                source_file: source_file.to_owned(),
            },
            metrics: ScopedIntegrityMetrics::default(),
            diagnostics: Vec::new(),
        }
    }

    /// Bounded diagnostics shared with the run's evidence.
    pub fn take_diagnostics(&mut self) -> Vec<serde_json::Value> {
        std::mem::take(&mut self.diagnostics)
    }

    /// One physical record failed to decode (CSV row / JSON line).
    pub fn parse_failure(&mut self, message: String) -> Result<()> {
        self.metrics
            .record(&self.scope, IntegrityCategory::ParseFailure, true, None)?;
        self.diagnostic(IntegrityCategory::ParseFailure, None, message)
    }

    /// Record all completed checks for one parsed record. `failed` is the
    /// category whose violation rejected the record, if any.
    pub fn observe(
        &mut self,
        trace: &IntegrityObservationTrace,
        failed: Option<IntegrityCategory>,
        event_timestamp_ns: Option<i64>,
    ) -> Result<()> {
        self.metrics
            .record_successes(&self.scope, trace.successful(failed), event_timestamp_ns)?;
        if let Some(category) = failed {
            self.metrics
                .record(&self.scope, category, true, event_timestamp_ns)?;
        }
        Ok(())
    }

    /// Timestamp-ordering observations. Each record after the first accepted
    /// record contributes one eligible ordering observation.
    pub fn ordering(&mut self, violated: bool, event_timestamp_ns: i64) -> Result<()> {
        self.metrics.record(
            &self.scope,
            IntegrityCategory::TimestampRegression,
            violated,
            Some(event_timestamp_ns),
        )
    }

    pub fn diagnostic(
        &mut self,
        category: IntegrityCategory,
        source_record: Option<u64>,
        message: impl Into<String>,
    ) -> Result<()> {
        let mut message = message.into();
        if message.len() > 1024 {
            message.truncate(1024);
        }
        if self.diagnostics.len() >= MAX_DIAGNOSTICS {
            return Ok(());
        }
        self.diagnostics.push(serde_json::json!({
            "category": category,
            "task_id": self.scope.task_id,
            "source_record": source_record,
            "message": message,
        }));
        Ok(())
    }

    /// Evaluate the compiled policy over the recorded observations.
    pub fn evaluate(&self, policy: &IntegrityPolicy) -> Result<PolicyOutcome> {
        let evaluation = evaluate_integrity_policy(policy, &self.metrics)?;
        let failed = evaluation.is_failed();
        let degraded = evaluation.is_degraded();
        let evaluation = serde_json::to_value(&evaluation)
            .map_err(|error| FinThesisError::InvalidConfiguration(error.to_string()))?;
        Ok(PolicyOutcome {
            status: if failed {
                "failed"
            } else if degraded {
                "degraded"
            } else {
                "ok"
            },
            failed,
            evaluation,
        })
    }
}

const MAX_DIAGNOSTICS: usize = 20;

/// Render shared policy violations as an actionable single-line diagnostic.
pub fn violation_messages(evaluation: &serde_json::Value) -> String {
    evaluation["violations"]
        .as_array()
        .map(|violations| {
            violations
                .iter()
                .map(|violation| {
                    format!(
                        "{} ({})",
                        violation["message"].as_str().unwrap_or("policy violation"),
                        violation["threshold"].as_str().unwrap_or("unknown")
                    )
                })
                .collect::<Vec<_>>()
                .join("; ")
        })
        .unwrap_or_default()
}

pub struct PolicyOutcome {
    pub status: &'static str,
    pub failed: bool,
    pub evaluation: serde_json::Value,
}
