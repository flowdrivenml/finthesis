//! One error shape for the whole clean step, so Forge and Studio can show the
//! line and value that stopped it.
use serde::Serialize;

#[derive(Debug, Clone, Serialize)]
pub struct CleanError {
    pub code: &'static str,
    pub message: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub line: Option<u64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub value: Option<String>,
}

pub type Result<T> = std::result::Result<T, CleanError>;

pub const L3_MESSAGE: &str =
    "This file has every single order (L3). FinThesis supports trades and L2 depth.";

impl CleanError {
    pub fn new(code: &'static str, message: impl Into<String>) -> Self {
        Self {
            code,
            message: message.into(),
            line: None,
            value: None,
        }
    }
    pub fn l3() -> Self {
        Self::new("l3", L3_MESSAGE)
    }
    pub fn at(mut self, line: u64) -> Self {
        self.line = Some(line);
        self
    }
    pub fn with_value(mut self, value: impl Into<String>) -> Self {
        let value: String = value.into();
        self.value = Some(value.chars().take(200).collect());
        self
    }
    /// Read failures from a decompressor or archive mean the input is damaged.
    pub fn read(error: impl std::fmt::Display) -> Self {
        let text = error.to_string();
        if text.contains("unpacked size limit") || text.contains("line length limit") {
            Self::new("limit", text)
        } else {
            Self::new("damaged", format!("The file is cut off or damaged: {text}"))
        }
    }
    pub fn io(error: impl std::fmt::Display) -> Self {
        Self::new("io", error.to_string())
    }
}

impl std::fmt::Display for CleanError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        if let Some(line) = self.line {
            write!(f, "Line {line}: ")?;
        }
        f.write_str(&self.message)?;
        if let Some(value) = &self.value {
            write!(f, " (value: {value:?})")?;
        }
        Ok(())
    }
}
impl std::error::Error for CleanError {}
