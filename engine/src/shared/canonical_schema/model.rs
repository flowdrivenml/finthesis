//! Declarative canonical event schemas.
//!
//! A canonical schema defines the payload columns of a canonical event type
//! independently of any data provider. The common FinThesis event envelope is
//! owned centrally and can never be redefined by a user schema.

use std::{fmt, sync::Arc};

use arrow_buffer::i256;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};

use super::value::{Scalar, parse_exact_decimal, rescale_exact};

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

const RESERVED_FIELD_NAMES: [&str; 7] = [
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
    fn new(code: &str, field: Option<&str>, message: impl Into<String>) -> Self {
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

    fn single(schema_id: Option<&str>, issue: SchemaIssue) -> Self {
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

    fn allowed_values(&self) -> Option<&[String]> {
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

fn normalized_document(
    header: &SchemaHeader,
    fields: &[CanonicalField],
) -> CanonicalSchemaDocument {
    let definitions = fields
        .iter()
        .map(|field| {
            let definition = &field.definition;
            let (field_type, precision, scale) = match &field.kind {
                FieldKind::Decimal128 { precision, scale } => (
                    "decimal128".to_owned(),
                    Some(i64::from(*precision)),
                    Some(i64::from(*scale)),
                ),
                FieldKind::Decimal256 { precision, scale } => (
                    "decimal256".to_owned(),
                    Some(i64::from(*precision)),
                    Some(i64::from(*scale)),
                ),
                other => (other.type_name(), None, None),
            };
            FieldDefinition {
                name: definition.name.clone(),
                field_type,
                precision,
                scale,
                values: definition.values.clone(),
                nullable: definition.nullable,
                unit: definition.unit.clone(),
                description: definition.description.clone(),
                minimum: definition.minimum.clone(),
                maximum: definition.maximum.clone(),
                positive: if field.positive { Some(true) } else { None },
                non_negative: if field.non_negative { Some(true) } else { None },
                finite: if field.finite { None } else { Some(false) },
                default: definition.default.clone(),
            }
        })
        .collect();
    CanonicalSchemaDocument {
        schema_version: SCHEMA_DOCUMENT_VERSION,
        schema: SchemaHeader {
            id: header.id.clone(),
            version: header.version,
            description: header.description.clone(),
        },
        fields: definitions,
    }
}

fn validate_identity(document: &CanonicalSchemaDocument) -> Vec<SchemaIssue> {
    let mut issues = Vec::new();
    if document.schema_version != SCHEMA_DOCUMENT_VERSION {
        issues.push(SchemaIssue::new(
            "unsupported_document_version",
            None,
            format!(
                "schema_version {} is unsupported; expected {SCHEMA_DOCUMENT_VERSION}",
                document.schema_version
            ),
        ));
    }
    let id = document.schema.id.as_str();
    if !valid_identifier(id) {
        issues.push(SchemaIssue::new(
            "invalid_schema_id",
            None,
            format!(
                "schema id {id:?} must match [a-z][a-z0-9_]* with at most {MAX_NAME_LEN} characters"
            ),
        ));
    } else if RESERVED_SCHEMA_IDS.contains(&id) {
        issues.push(SchemaIssue::new(
            "reserved_schema_id",
            None,
            format!("schema id '{id}' is reserved for a built-in canonical schema"),
        ));
    }
    if document.schema.version == 0 {
        issues.push(SchemaIssue::new(
            "invalid_schema_version",
            None,
            "schema version must be at least 1",
        ));
    }
    if let Some(description) = &document.schema.description
        && description.len() > 1024
    {
        issues.push(SchemaIssue::new(
            "invalid_description",
            None,
            "schema description must not exceed 1024 characters",
        ));
    }
    issues
}

fn valid_identifier(value: &str) -> bool {
    let bytes = value.as_bytes();
    !bytes.is_empty()
        && bytes.len() <= MAX_NAME_LEN
        && bytes[0].is_ascii_lowercase()
        && bytes
            .iter()
            .all(|byte| byte.is_ascii_lowercase() || byte.is_ascii_digit() || *byte == b'_')
}

fn compile_field(definition: &FieldDefinition) -> Result<CanonicalField, Vec<SchemaIssue>> {
    let mut issues = Vec::new();
    let name = definition.name.as_str();
    if !valid_identifier(name) {
        issues.push(SchemaIssue::new(
            "invalid_field_name",
            Some(name),
            format!("field name must match [a-z][a-z0-9_]* with at most {MAX_NAME_LEN} characters"),
        ));
    } else if RESERVED_FIELD_NAMES.contains(&name) {
        issues.push(SchemaIssue::new(
            "reserved_field",
            Some(name),
            format!("field name '{name}' is reserved by the common canonical event envelope"),
        ));
    }
    if definition
        .unit
        .as_deref()
        .is_some_and(|unit| unit.trim().is_empty() || unit.len() > 64)
    {
        issues.push(SchemaIssue::new(
            "invalid_unit",
            Some(name),
            "unit must be a non-empty label of at most 64 characters",
        ));
    }
    if definition
        .description
        .as_deref()
        .is_some_and(|text| text.len() > 512)
    {
        issues.push(SchemaIssue::new(
            "invalid_description",
            Some(name),
            "field description must not exceed 512 characters",
        ));
    }
    let kind = match parse_kind(definition, name, &mut issues) {
        Some(kind) => kind,
        None => return Err(issues),
    };
    let positive = definition.positive.unwrap_or(false);
    let non_negative = definition.non_negative.unwrap_or(false);
    let finite = definition.finite.unwrap_or(true);
    if positive && non_negative {
        issues.push(SchemaIssue::new(
            "invalid_constraint",
            Some(name),
            "positive and non_negative cannot both be declared",
        ));
    }
    if (positive || non_negative) && !kind.is_numeric() {
        issues.push(SchemaIssue::new(
            "invalid_constraint",
            Some(name),
            format!(
                "positive/non_negative constraints require a numeric type; found {}",
                kind.type_name()
            ),
        ));
    }
    if definition.finite.is_some() && !matches!(kind, FieldKind::Float32 | FieldKind::Float64) {
        issues.push(SchemaIssue::new(
            "invalid_constraint",
            Some(name),
            "finite is only meaningful for float32 and float64 fields",
        ));
    }
    let minimum = match definition.minimum.as_deref() {
        Some(text) => match parse_literal(&kind, definition.values.as_deref(), text) {
            Ok(value) => Some(value),
            Err(message) => {
                issues.push(SchemaIssue::new(
                    "invalid_constraint",
                    Some(name),
                    format!("invalid minimum {text:?}: {message}"),
                ));
                None
            }
        },
        None => None,
    };
    let maximum = match definition.maximum.as_deref() {
        Some(text) => match parse_literal(&kind, definition.values.as_deref(), text) {
            Ok(value) => Some(value),
            Err(message) => {
                issues.push(SchemaIssue::new(
                    "invalid_constraint",
                    Some(name),
                    format!("invalid maximum {text:?}: {message}"),
                ));
                None
            }
        },
        None => None,
    };
    if let (Some(minimum), Some(maximum)) = (&minimum, &maximum)
        && compare_scalars(minimum, maximum).is_some_and(|order| order.is_gt())
    {
        issues.push(SchemaIssue::new(
            "invalid_constraint",
            Some(name),
            "minimum must not exceed maximum",
        ));
    }
    let field = CanonicalField {
        definition: definition.clone(),
        kind,
        minimum,
        maximum,
        positive,
        non_negative,
        finite,
    };
    if let Some(default) = &definition.default {
        match literal_text(default) {
            Some(text) => match parse_literal_for(&field, &text) {
                Ok(value) => {
                    if let Err(message) = field.check(&value) {
                        issues.push(SchemaIssue::new(
                            "invalid_default",
                            Some(name),
                            format!("default value {text:?} violates the declared constraints: {message}"),
                        ));
                    }
                }
                Err(message) => issues.push(SchemaIssue::new(
                    "invalid_default",
                    Some(name),
                    format!(
                        "default value {text:?} is incompatible with {}: {message}",
                        field.kind.type_name()
                    ),
                )),
            },
            None => issues.push(SchemaIssue::new(
                "invalid_default",
                Some(name),
                "default must be a string, number or boolean literal",
            )),
        }
    }
    if issues.is_empty() {
        Ok(field)
    } else {
        Err(issues)
    }
}

fn parse_kind(
    definition: &FieldDefinition,
    name: &str,
    issues: &mut Vec<SchemaIssue>,
) -> Option<FieldKind> {
    let token = definition.field_type.as_str();
    let reject_decimal_attributes = |issues: &mut Vec<SchemaIssue>| {
        if definition.precision.is_some() || definition.scale.is_some() {
            issues.push(SchemaIssue::new(
                "invalid_type_attribute",
                Some(name),
                format!("precision/scale are only valid for decimal types; found '{token}'"),
            ));
        }
    };
    let kind = match token {
        "bool" | "boolean" => {
            reject_decimal_attributes(issues);
            FieldKind::Boolean
        }
        "int8" => {
            reject_decimal_attributes(issues);
            FieldKind::Int8
        }
        "int16" => {
            reject_decimal_attributes(issues);
            FieldKind::Int16
        }
        "int32" => {
            reject_decimal_attributes(issues);
            FieldKind::Int32
        }
        "int64" => {
            reject_decimal_attributes(issues);
            FieldKind::Int64
        }
        "uint8" => {
            reject_decimal_attributes(issues);
            FieldKind::UInt8
        }
        "uint16" => {
            reject_decimal_attributes(issues);
            FieldKind::UInt16
        }
        "uint32" => {
            reject_decimal_attributes(issues);
            FieldKind::UInt32
        }
        "uint64" => {
            reject_decimal_attributes(issues);
            FieldKind::UInt64
        }
        "float32" => {
            reject_decimal_attributes(issues);
            FieldKind::Float32
        }
        "float64" | "float" => {
            reject_decimal_attributes(issues);
            FieldKind::Float64
        }
        "decimal" | "decimal128" | "decimal256" => {
            let precision = definition.precision.unwrap_or(0);
            let scale = definition.scale.unwrap_or(0);
            let maximum = if token == "decimal128" {
                DECIMAL128_MAX_PRECISION
            } else {
                MAX_PRECISION
            };
            let mut valid = true;
            if !(1..=maximum).contains(&precision) {
                issues.push(SchemaIssue::new(
                    "invalid_decimal_precision",
                    Some(name),
                    format!("decimal precision must be between 1 and {maximum}; found {precision}"),
                ));
                valid = false;
            }
            if scale < 0 || scale > precision {
                issues.push(SchemaIssue::new(
                    "invalid_decimal_scale",
                    Some(name),
                    format!(
                        "decimal scale must be between 0 and the precision {precision}; found {scale}"
                    ),
                ));
                valid = false;
            }
            if !valid {
                return None;
            }
            if precision <= DECIMAL128_MAX_PRECISION && token != "decimal256" {
                FieldKind::Decimal128 {
                    precision: precision as u8,
                    scale: scale as i8,
                }
            } else {
                FieldKind::Decimal256 {
                    precision: precision as u8,
                    scale: scale as i8,
                }
            }
        }
        "string" | "utf8" => {
            reject_decimal_attributes(issues);
            FieldKind::String
        }
        "binary" => {
            reject_decimal_attributes(issues);
            FieldKind::Binary
        }
        "timestamp_ns" => {
            reject_decimal_attributes(issues);
            FieldKind::TimestampNs
        }
        "enum" => {
            reject_decimal_attributes(issues);
            match &definition.values {
                None => {
                    issues.push(SchemaIssue::new(
                        "invalid_enum",
                        Some(name),
                        "enum fields require a non-empty values list",
                    ));
                    return None;
                }
                Some(values) => {
                    let mut seen = std::collections::BTreeSet::new();
                    if values.is_empty() || values.len() > MAX_ENUM_VALUES {
                        issues.push(SchemaIssue::new(
                            "invalid_enum",
                            Some(name),
                            format!("enum fields require between 1 and {MAX_ENUM_VALUES} values"),
                        ));
                        return None;
                    }
                    for value in values {
                        if value.is_empty() || value.len() > 128 {
                            issues.push(SchemaIssue::new(
                                "invalid_enum",
                                Some(name),
                                "enum values must be non-empty strings of at most 128 characters",
                            ));
                            return None;
                        }
                        if !seen.insert(value.as_str()) {
                            issues.push(SchemaIssue::new(
                                "invalid_enum",
                                Some(name),
                                format!("enum value {value:?} is declared more than once"),
                            ));
                            return None;
                        }
                    }
                    FieldKind::Enum {
                        values: values.clone(),
                    }
                }
            }
        }
        other => {
            issues.push(SchemaIssue::new(
                "unsupported_type",
                Some(name),
                format!(
                    "unsupported field type {other:?}; supported types are bool, int8..int64, uint8..uint64, float32, float64, decimal, decimal128, decimal256, string, binary, timestamp_ns and enum"
                ),
            ));
            return None;
        }
    };
    if definition.values.is_some() && !matches!(kind, FieldKind::Enum { .. } | FieldKind::String) {
        issues.push(SchemaIssue::new(
            "invalid_type_attribute",
            Some(name),
            "values are only valid for enum and string fields",
        ));
    }
    if let (FieldKind::String, Some(values)) = (&kind, &definition.values) {
        let mut seen = std::collections::BTreeSet::new();
        if values.is_empty() || values.len() > MAX_ENUM_VALUES {
            issues.push(SchemaIssue::new(
                "invalid_enum",
                Some(name),
                format!("values must contain between 1 and {MAX_ENUM_VALUES} entries"),
            ));
            return None;
        }
        for value in values {
            if value.is_empty() || value.len() > 128 || !seen.insert(value.as_str()) {
                issues.push(SchemaIssue::new(
                    "invalid_enum",
                    Some(name),
                    "allowed string values must be unique non-empty strings of at most 128 characters",
                ));
                return None;
            }
        }
    }
    Some(kind)
}

// -----------------------------------------------------------------------------
// Literal parsing, constraint checks and comparisons
// -----------------------------------------------------------------------------

fn literal_text(value: &Value) -> Option<String> {
    match value {
        Value::String(text) => Some(text.clone()),
        Value::Bool(flag) => Some(flag.to_string()),
        Value::Number(number) => Some(number.to_string()),
        _ => None,
    }
}

fn parse_literal(
    kind: &FieldKind,
    values: Option<&[String]>,
    text: &str,
) -> Result<Scalar, String> {
    let scalar = match kind {
        FieldKind::Boolean => match text.trim().to_ascii_lowercase().as_str() {
            "true" | "1" => Scalar::Boolean(true),
            "false" | "0" => Scalar::Boolean(false),
            _ => return Err(format!("expected a boolean, found {text:?}")),
        },
        FieldKind::Int8 | FieldKind::Int16 | FieldKind::Int32 | FieldKind::Int64 => {
            let parsed: i128 = text
                .trim()
                .parse()
                .map_err(|_| format!("expected a signed integer, found {text:?}"))?;
            let (low, high) = signed_range(kind);
            if parsed < low || parsed > high {
                return Err(format!(
                    "value {parsed} is outside the {} range",
                    kind.type_name()
                ));
            }
            Scalar::Signed(parsed)
        }
        FieldKind::UInt8 | FieldKind::UInt16 | FieldKind::UInt32 | FieldKind::UInt64 => {
            let parsed: u128 = text
                .trim()
                .parse()
                .map_err(|_| format!("expected an unsigned integer, found {text:?}"))?;
            if parsed > unsigned_range(kind) {
                return Err(format!(
                    "value {parsed} is outside the {} range",
                    kind.type_name()
                ));
            }
            Scalar::Unsigned(parsed)
        }
        FieldKind::Float32 | FieldKind::Float64 => {
            let parsed: f64 = text
                .trim()
                .parse()
                .map_err(|_| format!("expected a finite floating-point number, found {text:?}"))?;
            if !parsed.is_finite() {
                return Err(format!(
                    "floating-point value must be finite, found {text:?}"
                ));
            }
            Scalar::Float(parsed)
        }
        FieldKind::Decimal128 { precision, scale } | FieldKind::Decimal256 { precision, scale } => {
            let (coefficient, source_scale) = parse_exact_decimal(text).map_err(|error| error.0)?;
            let scaled = rescale_exact(coefficient, source_scale, *precision, *scale)
                .map_err(|error| error.0)?;
            Scalar::Decimal(scaled)
        }
        FieldKind::String => {
            if let Some(allowed) = values
                && !allowed.iter().any(|value| value == text)
            {
                return Err(format!(
                    "value {text:?} is not one of the declared values {allowed:?}"
                ));
            }
            Scalar::Text(text.to_owned())
        }
        FieldKind::Binary => Scalar::Binary(text.as_bytes().to_vec()),
        FieldKind::TimestampNs => {
            let parsed: i64 = text
                .trim()
                .parse()
                .map_err(|_| format!("expected an integer nanosecond timestamp, found {text:?}"))?;
            Scalar::Timestamp(parsed)
        }
        FieldKind::Enum { values } => {
            if !values.iter().any(|value| value == text) {
                return Err(format!(
                    "value {text:?} is not one of the declared enum values {values:?}"
                ));
            }
            Scalar::Text(text.to_owned())
        }
    };
    Ok(scalar)
}

fn parse_literal_for(field: &CanonicalField, text: &str) -> Result<Scalar, String> {
    parse_literal(&field.kind, field.definition.values.as_deref(), text)
}

fn signed_range(kind: &FieldKind) -> (i128, i128) {
    match kind {
        FieldKind::Int8 => (i128::from(i8::MIN), i128::from(i8::MAX)),
        FieldKind::Int16 => (i128::from(i16::MIN), i128::from(i16::MAX)),
        FieldKind::Int32 => (i128::from(i32::MIN), i128::from(i32::MAX)),
        _ => (i64::MIN as i128, i64::MAX as i128),
    }
}

fn unsigned_range(kind: &FieldKind) -> u128 {
    match kind {
        FieldKind::UInt8 => u128::from(u8::MAX),
        FieldKind::UInt16 => u128::from(u16::MAX),
        FieldKind::UInt32 => u128::from(u32::MAX),
        _ => u64::MAX as u128,
    }
}

/// Deterministic ordering between two values of the same field kind.
pub fn compare_scalars(left: &Scalar, right: &Scalar) -> Option<std::cmp::Ordering> {
    match (left, right) {
        (Scalar::Signed(a), Scalar::Signed(b)) => Some(a.cmp(b)),
        (Scalar::Unsigned(a), Scalar::Unsigned(b)) => Some(a.cmp(b)),
        (Scalar::Float(a), Scalar::Float(b)) => a.partial_cmp(b),
        (Scalar::Decimal(a), Scalar::Decimal(b)) => Some(a.cmp(b)),
        (Scalar::Timestamp(a), Scalar::Timestamp(b)) => Some(a.cmp(b)),
        (Scalar::Text(a), Scalar::Text(b)) => Some(a.cmp(b)),
        _ => None,
    }
}

impl CanonicalField {
    /// Check one value against the field's declared constraints.
    pub fn check(&self, value: &Scalar) -> Result<(), String> {
        let kind_matches = matches!(
            (&self.kind, value),
            (FieldKind::Boolean, Scalar::Boolean(_))
                | (
                    FieldKind::Int8 | FieldKind::Int16 | FieldKind::Int32 | FieldKind::Int64,
                    Scalar::Signed(_)
                )
                | (
                    FieldKind::UInt8 | FieldKind::UInt16 | FieldKind::UInt32 | FieldKind::UInt64,
                    Scalar::Unsigned(_)
                )
                | (FieldKind::Float32 | FieldKind::Float64, Scalar::Float(_))
                | (
                    FieldKind::Decimal128 { .. } | FieldKind::Decimal256 { .. },
                    Scalar::Decimal(_)
                )
                | (FieldKind::String | FieldKind::Enum { .. }, Scalar::Text(_))
                | (FieldKind::Binary, Scalar::Binary(_))
                | (FieldKind::TimestampNs, Scalar::Timestamp(_))
        );
        if !kind_matches {
            return Err(format!(
                "value does not match declared type {}",
                self.kind.type_name()
            ));
        }
        if let Scalar::Float(number) = value
            && self.finite
            && !number.is_finite()
        {
            return Err("floating-point value must be finite".to_owned());
        }
        if let Some(values) = self.kind.allowed_values()
            && let Scalar::Text(text) = value
            && !values.iter().any(|value| value == text)
        {
            return Err(format!(
                "value {text:?} is not one of the declared enum values"
            ));
        }
        if let Some(values) = &self.definition.values
            && let (FieldKind::String, Scalar::Text(text)) = (&self.kind, value)
            && !values.iter().any(|value| value == text)
        {
            return Err(format!("value {text:?} is not one of the allowed values"));
        }
        if let Some(minimum) = &self.minimum
            && compare_scalars(value, minimum).is_some_and(|order| order.is_lt())
        {
            return Err("value is below the declared minimum".to_owned());
        }
        if let Some(maximum) = &self.maximum
            && compare_scalars(value, maximum).is_some_and(|order| order.is_gt())
        {
            return Err("value exceeds the declared maximum".to_owned());
        }
        if self.positive && !is_strictly_positive(value) {
            return Err("value must be greater than zero".to_owned());
        }
        if self.non_negative && !is_non_negative(value) {
            return Err("value must not be negative".to_owned());
        }
        Ok(())
    }

    /// Parse and validate a textual source value.
    pub fn parse_text(&self, text: &str) -> Result<Scalar, String> {
        let value = parse_literal_from_kind(self, text)?;
        self.check(&value)?;
        Ok(value)
    }

    /// Parse a decimal/text source value with an optional exact multiplier.
    pub fn parse_decimal_text(
        &self,
        text: &str,
        multiplier: Option<&i256>,
    ) -> Result<Scalar, String> {
        let value = match &self.kind {
            FieldKind::Decimal128 { precision, scale }
            | FieldKind::Decimal256 { precision, scale } => {
                let (coefficient, source_scale) =
                    parse_exact_decimal(text).map_err(|error| error.0)?;
                let scaled = rescale_exact(coefficient, source_scale, *precision, *scale)
                    .map_err(|error| error.0)?;
                Scalar::Decimal(scaled)
            }
            _ => parse_literal_from_kind(self, text)?,
        };
        let value = match (value, multiplier) {
            (Scalar::Decimal(coefficient), Some(multiplier)) => {
                let (precision, _) = self.kind.decimal_shape().expect("decimal kind");
                let product = coefficient
                    .checked_mul(*multiplier)
                    .ok_or_else(|| "decimal multiplication overflow".to_owned())?;
                let digits = super::value::decimal_digits(product);
                if digits > u32::from(precision) {
                    return Err(format!(
                        "scaled value requires {digits} digits, exceeding precision {precision}"
                    ));
                }
                Scalar::Decimal(product)
            }
            (Scalar::Signed(value), Some(multiplier)) => {
                let scaled = i256::from_i128(value)
                    .checked_mul(*multiplier)
                    .ok_or_else(|| "integer scaling overflow".to_owned())?;
                Scalar::Signed(
                    scaled
                        .to_i128()
                        .ok_or_else(|| "integer scaling overflow".to_owned())?,
                )
            }
            (value, None) => value,
            (_, Some(_)) => {
                return Err(format!(
                    "multiplier requires a decimal or signed integer field; found {}",
                    self.kind.type_name()
                ));
            }
        };
        self.check(&value)?;
        Ok(value)
    }
}

fn parse_literal_from_kind(field: &CanonicalField, text: &str) -> Result<Scalar, String> {
    parse_literal(&field.kind, field.definition.values.as_deref(), text)
}

fn is_strictly_positive(value: &Scalar) -> bool {
    match value {
        Scalar::Signed(value) => *value > 0,
        Scalar::Unsigned(value) => *value > 0,
        Scalar::Float(value) => *value > 0.0,
        Scalar::Decimal(value) => *value > i256::ZERO,
        _ => true,
    }
}

fn is_non_negative(value: &Scalar) -> bool {
    match value {
        Scalar::Signed(value) => *value >= 0,
        Scalar::Unsigned(_) => true,
        Scalar::Float(value) => *value >= 0.0,
        Scalar::Decimal(value) => *value >= i256::ZERO,
        _ => true,
    }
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
