//! Declarative canonical event schemas.
//!
//! A canonical schema defines the payload columns of a canonical event type
//! independently of any data provider. The common FinThesis event envelope is
//! owned centrally and can never be redefined by a user schema.

use std::{fmt, sync::Arc};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};

use super::validate::{compile_field, normalized_document, validate_identity};
use super::value::Scalar;

pub const SCHEMA_DOCUMENT_VERSION: u32 = 1;
pub const MAX_FIELDS: usize = 256;
pub const MAX_NAME_LEN: usize = 64;
pub const MAX_ENUM_VALUES: usize = 256;
pub const MAX_PRECISION: i64 = 76;
pub const DECIMAL128_MAX_PRECISION: i64 = 38;

/// Envelope columns managed centrally by FinThesis. User schemas may not
/// declare, rename or override them.
pub const ENVELOPE_FIELDS: [&str; 6] = [
    "event_timestamp_ns",
    "system_timestamp_ns",
    "exchange",
    "instrument_id",
    "symbol",
    "stream_id",
];

/// Built-in canonical schemas. A user-defined schema cannot reuse these IDs.
pub const RESERVED_SCHEMA_IDS: [&str; 2] = ["trade", "l2_level_update"];

pub(super) const RESERVED_FIELD_NAMES: [&str; 7] = [
    "event_timestamp_ns",
    "system_timestamp_ns",
    "exchange",
    "instrument_id",
    "symbol",
    "stream_id",
    "stream_rank",
];

// -----------------------------------------------------------------------------
// Wire document
// -----------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CanonicalSchemaDocument {
    pub schema_version: u32,
    pub schema: SchemaHeader,
    #[serde(default)]
    pub fields: Vec<FieldDefinition>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SchemaHeader {
    pub id: String,
    pub version: u32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub description: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FieldDefinition {
    pub name: String,
    #[serde(rename = "type")]
    pub field_type: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub precision: Option<i64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub scale: Option<i64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub values: Option<Vec<String>>,
    #[serde(default)]
    pub nullable: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub unit: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub description: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub minimum: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub maximum: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub positive: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub non_negative: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub finite: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub default: Option<Value>,
}

// -----------------------------------------------------------------------------
// Validation diagnostics
// -----------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SchemaIssue {
    pub code: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub field: Option<String>,
    pub message: String,
}

impl SchemaIssue {
    pub(super) fn new(code: &str, field: Option<&str>, message: impl Into<String>) -> Self {
        Self {
            code: code.to_owned(),
            field: field.map(str::to_owned),
            message: message.into(),
        }
    }
}

impl fmt::Display for SchemaIssue {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match &self.field {
            Some(field) => write!(
                formatter,
                "field '{field}': {} ({})",
                self.message, self.code
            ),
            None => write!(formatter, "{} ({})", self.message, self.code),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SchemaError {
    pub schema_id: Option<String>,
    pub issues: Vec<SchemaIssue>,
}

impl SchemaError {
    pub fn new(schema_id: Option<String>, issues: Vec<SchemaIssue>) -> Self {
        Self { schema_id, issues }
    }

    pub(super) fn single(schema_id: Option<&str>, issue: SchemaIssue) -> Self {
        Self {
            schema_id: schema_id.map(str::to_owned),
            issues: vec![issue],
        }
    }
}

impl fmt::Display for SchemaError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        let subject = match &self.schema_id {
            Some(id) => format!("canonical schema '{id}'"),
            None => "canonical schema".to_owned(),
        };
        match self.issues.as_slice() {
            [] => write!(formatter, "{subject} is invalid"),
            [issue] => write!(formatter, "{subject}: {issue}"),
            issues => {
                write!(formatter, "{subject} has {} problems:", issues.len())?;
                for issue in issues {
                    write!(formatter, "; {issue}")?;
                }
                Ok(())
            }
        }
    }
}

impl std::error::Error for SchemaError {}

// -----------------------------------------------------------------------------
// Validated schema
// -----------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq)]
pub struct CanonicalField {
    pub definition: FieldDefinition,
    pub kind: FieldKind,
    pub minimum: Option<Scalar>,
    pub maximum: Option<Scalar>,
    pub positive: bool,
    pub non_negative: bool,
    pub finite: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum FieldKind {
    Boolean,
    Int8,
    Int16,
    Int32,
    Int64,
    UInt8,
    UInt16,
    UInt32,
    UInt64,
    Float32,
    Float64,
    Decimal128 { precision: u8, scale: i8 },
    Decimal256 { precision: u8, scale: i8 },
    String,
    Binary,
    TimestampNs,
    Enum { values: Vec<String> },
}

impl FieldKind {
    /// Whether a source multiplier can scale this type exactly.
    pub fn supports_multiplier(&self) -> bool {
        matches!(
            self,
            Self::Decimal128 { .. }
                | Self::Decimal256 { .. }
                | Self::Int8
                | Self::Int16
                | Self::Int32
                | Self::Int64
        )
    }

    pub fn type_name(&self) -> String {
        match self {
            Self::Boolean => "bool".to_owned(),
            Self::Int8 => "int8".to_owned(),
            Self::Int16 => "int16".to_owned(),
            Self::Int32 => "int32".to_owned(),
            Self::Int64 => "int64".to_owned(),
            Self::UInt8 => "uint8".to_owned(),
            Self::UInt16 => "uint16".to_owned(),
            Self::UInt32 => "uint32".to_owned(),
            Self::UInt64 => "uint64".to_owned(),
            Self::Float32 => "float32".to_owned(),
            Self::Float64 => "float64".to_owned(),
            Self::Decimal128 { precision, scale } => {
                format!("decimal128({precision},{scale})")
            }
            Self::Decimal256 { precision, scale } => {
                format!("decimal256({precision},{scale})")
            }
            Self::String => "string".to_owned(),
            Self::Binary => "binary".to_owned(),
            Self::TimestampNs => "timestamp_ns".to_owned(),
            Self::Enum { .. } => "enum".to_owned(),
        }
    }

    pub fn is_numeric(&self) -> bool {
        matches!(
            self,
            Self::Int8
                | Self::Int16
                | Self::Int32
                | Self::Int64
                | Self::UInt8
                | Self::UInt16
                | Self::UInt32
                | Self::UInt64
                | Self::Float32
                | Self::Float64
                | Self::Decimal128 { .. }
                | Self::Decimal256 { .. }
        )
    }

    pub fn is_ordered(&self) -> bool {
        self.is_numeric() || matches!(self, Self::TimestampNs)
    }

    pub fn decimal_shape(&self) -> Option<(u8, i8)> {
        match self {
            Self::Decimal128 { precision, scale } | Self::Decimal256 { precision, scale } => {
                Some((*precision, *scale))
            }
            _ => None,
        }
    }

    pub(super) fn allowed_values(&self) -> Option<&[String]> {
        match self {
            Self::Enum { values } => Some(values),
            _ => None,
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct CanonicalSchema {
    pub id: String,
    pub version: u32,
    pub description: Option<String>,
    pub fields: Vec<CanonicalField>,
    document: CanonicalSchemaDocument,
}

impl CanonicalSchema {
    /// Parse and fully validate a TOML schema document.
    #[cfg(feature = "historical")]
    pub fn parse_toml(text: &str) -> Result<Self, SchemaError> {
        let document: CanonicalSchemaDocument = toml::from_str(text).map_err(|error| {
            SchemaError::single(
                None,
                SchemaIssue::new("malformed_document", None, error.to_string()),
            )
        })?;
        Self::from_document(document)
    }

    /// Parse and fully validate a JSON schema document.
    pub fn parse_json(text: &str) -> Result<Self, SchemaError> {
        let document: CanonicalSchemaDocument = serde_json::from_str(text).map_err(|error| {
            SchemaError::single(
                None,
                SchemaIssue::new("malformed_document", None, error.to_string()),
            )
        })?;
        Self::from_document(document)
    }

    /// Validate an already-deserialized document and compile its field metadata.
    pub fn from_document(document: CanonicalSchemaDocument) -> Result<Self, SchemaError> {
        let id = document.schema.id.clone();
        let issues = validate_identity(&document);
        if !issues.is_empty() {
            return Err(SchemaError::new(Some(id), issues));
        }
        let mut issues = Vec::new();
        if document.fields.is_empty() {
            issues.push(SchemaIssue::new(
                "empty_schema",
                None,
                "a canonical schema must declare at least one payload field",
            ));
        }
        if document.fields.len() > MAX_FIELDS {
            issues.push(SchemaIssue::new(
                "too_many_fields",
                None,
                format!(
                    "schema declares {} fields; at most {MAX_FIELDS} are supported",
                    document.fields.len()
                ),
            ));
        }
        let mut seen = std::collections::BTreeSet::new();
        for definition in &document.fields {
            if !seen.insert(definition.name.as_str()) {
                issues.push(SchemaIssue::new(
                    "duplicate_field",
                    Some(&definition.name),
                    "field name is declared more than once",
                ));
            }
        }
        let mut fields = Vec::with_capacity(document.fields.len());
        for definition in &document.fields {
            match compile_field(definition) {
                Ok(field) => fields.push(field),
                Err(field_issues) => issues.extend(field_issues),
            }
        }
        if !issues.is_empty() {
            return Err(SchemaError::new(Some(id), issues));
        }
        // Fingerprints and evidence use one normalized canonical representation,
        // independent of TOML/JSON formatting, omitted defaults or type aliases.
        let document = normalized_document(&document.schema, &fields);
        Ok(Self {
            id: document.schema.id.clone(),
            version: document.schema.version,
            description: document.schema.description.clone(),
            fields,
            document,
        })
    }

    /// The canonical validated document. Serialization of this value is the
    /// explicit representation used for schema fingerprints.
    pub fn document(&self) -> &CanonicalSchemaDocument {
        &self.document
    }

    /// Deterministic SHA-256 fingerprint of the canonical schema definition.
    pub fn fingerprint(&self) -> String {
        fingerprint_document(&self.document)
    }

    pub fn field(&self, name: &str) -> Option<&CanonicalField> {
        self.fields
            .iter()
            .find(|field| field.definition.name == name)
    }

    pub fn reference(&self) -> String {
        format!("{}@{}", self.id, self.version)
    }
}

/// Canonical JSON representation hashed for schema identity.
pub fn canonical_document_json(document: &CanonicalSchemaDocument) -> String {
    serde_json::to_string(document).unwrap_or_default()
}

pub fn fingerprint_document(document: &CanonicalSchemaDocument) -> String {
    let mut hasher = Sha256::new();
    hasher.update(canonical_document_json(document).as_bytes());
    let digest = hasher.finalize();
    let mut text = String::with_capacity(digest.len() * 2);
    for byte in digest {
        text.push_str(&format!("{byte:02x}"));
    }
    text
}

// -----------------------------------------------------------------------------
// Envelope columns
// -----------------------------------------------------------------------------

/// Physical description of a managed envelope column.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct EnvelopeColumn {
    pub name: &'static str,
    pub nullable: bool,
}

pub const ENVELOPE_COLUMNS: [EnvelopeColumn; 6] = [
    EnvelopeColumn {
        name: "event_timestamp_ns",
        nullable: false,
    },
    EnvelopeColumn {
        name: "system_timestamp_ns",
        nullable: true,
    },
    EnvelopeColumn {
        name: "exchange",
        nullable: false,
    },
    EnvelopeColumn {
        name: "instrument_id",
        nullable: false,
    },
    EnvelopeColumn {
        name: "symbol",
        nullable: false,
    },
    EnvelopeColumn {
        name: "stream_id",
        nullable: false,
    },
];

/// Field names that must be mapped by a custom normalization profile.
pub fn envelope_source_fields() -> &'static [&'static str] {
    &["event_timestamp_ns", "system_timestamp_ns"]
}

/// Envelope field names supplied by the prepared job, never by source fields.
pub fn envelope_context_fields() -> &'static [&'static str] {
    &["exchange", "instrument_id", "symbol", "stream_id"]
}

// -----------------------------------------------------------------------------
// Arrow physical schema
// -----------------------------------------------------------------------------

#[cfg(feature = "parquet")]
mod arrow_impl {
    use super::*;
    use arrow_schema::{DataType, Field, Schema, SchemaRef, TimeUnit};

    /// Arrow physical type for a validated canonical field.
    pub fn arrow_data_type(kind: &FieldKind) -> DataType {
        match kind {
            FieldKind::Boolean => DataType::Boolean,
            FieldKind::Int8 => DataType::Int8,
            FieldKind::Int16 => DataType::Int16,
            FieldKind::Int32 => DataType::Int32,
            FieldKind::Int64 => DataType::Int64,
            FieldKind::UInt8 => DataType::UInt8,
            FieldKind::UInt16 => DataType::UInt16,
            FieldKind::UInt32 => DataType::UInt32,
            FieldKind::UInt64 => DataType::UInt64,
            FieldKind::Float32 => DataType::Float32,
            FieldKind::Float64 => DataType::Float64,
            FieldKind::Decimal128 { precision, scale } => DataType::Decimal128(*precision, *scale),
            FieldKind::Decimal256 { precision, scale } => DataType::Decimal256(*precision, *scale),
            FieldKind::String | FieldKind::Enum { .. } => DataType::Utf8,
            FieldKind::Binary => DataType::Binary,
            FieldKind::TimestampNs => DataType::Timestamp(TimeUnit::Nanosecond, None),
        }
    }

    impl CanonicalSchema {
        /// Arrow schema of the publication: common envelope plus payload fields.
        pub fn arrow_schema(&self) -> SchemaRef {
            let mut fields = Vec::with_capacity(ENVELOPE_COLUMNS.len() + self.fields.len());
            for column in ENVELOPE_COLUMNS {
                let data_type = match column.name {
                    "event_timestamp_ns" | "instrument_id" | "system_timestamp_ns" => {
                        DataType::Int64
                    }
                    _ => DataType::Utf8,
                };
                fields.push(Field::new(column.name, data_type, column.nullable));
            }
            for field in &self.fields {
                fields.push(Field::new(
                    field.definition.name.as_str(),
                    arrow_data_type(&field.kind),
                    field.definition.nullable,
                ));
            }
            Arc::new(Schema::new(fields))
        }
    }
}

#[cfg(feature = "parquet")]
pub use arrow_impl::arrow_data_type;
