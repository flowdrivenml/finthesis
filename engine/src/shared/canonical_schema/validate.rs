//! Validation and literal parsing for declarative canonical schemas.
//!
//! Field compilation, constraint checks, literal parsing and the normalized
//! canonical document used for fingerprints live here; the document types and
//! the validated schema API live in `model`.

use arrow_buffer::i256;
use serde_json::Value;

use super::model::{
    CanonicalField, CanonicalSchemaDocument, DECIMAL128_MAX_PRECISION, FieldDefinition, FieldKind,
    MAX_ENUM_VALUES, MAX_NAME_LEN, MAX_PRECISION, RESERVED_FIELD_NAMES, RESERVED_SCHEMA_IDS,
    SCHEMA_DOCUMENT_VERSION, SchemaHeader, SchemaIssue,
};
use super::value::{Scalar, parse_exact_decimal, rescale_exact};

pub(super) fn normalized_document(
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

pub(super) fn validate_identity(document: &CanonicalSchemaDocument) -> Vec<SchemaIssue> {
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

pub(super) fn compile_field(
    definition: &FieldDefinition,
) -> Result<CanonicalField, Vec<SchemaIssue>> {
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
