//! Typed decoding of source values into canonical field scalars.
//!
//! No dynamic row containers or per-value schema lookups are used: every
//! mapping was compiled into a typed column plan before reading records.

use arrow_buffer::i256;

use crate::shared::canonical_schema::{
    FieldKind, Scalar, decimal_digits, parse_exact_decimal, rescale_exact,
};

use super::plan::{CompiledColumn, TimestampColumn};

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum DecodeError {
    /// A value violates the declared record contract (missing, unparsable,
    /// out of range for its declared type, or rejected by a constraint).
    InvalidRecord(String),
    /// A numerical transformation could not be represented exactly.
    TransformationFailure(String),
}

impl DecodeError {
    pub fn message(&self) -> &str {
        match self {
            Self::InvalidRecord(message) | Self::TransformationFailure(message) => message,
        }
    }
}

/// A raw source value before typed decoding.
#[derive(Debug, Clone, Copy)]
pub enum RawField<'a> {
    /// The record does not contain this field at all.
    Missing,
    /// Raw CSV field bytes.
    Bytes(&'a [u8]),
    /// Parsed JSONL value.
    Json(&'a serde_json::Value),
}

fn token_matches(tokens: &[String], text: &str) -> bool {
    tokens.iter().any(|token| token == text)
}

fn token_matches_bytes(tokens: &[String], bytes: &[u8]) -> bool {
    tokens.iter().any(|token| token.as_bytes() == bytes)
}

/// Extract a trimmed UTF-8 text view, rejecting null tokens.
fn text_value<'a>(
    raw: RawField<'a>,
    null_tokens: &[String],
    trim: bool,
    label: &str,
) -> Result<Option<String>, DecodeError> {
    match raw {
        RawField::Missing => Ok(None),
        RawField::Bytes(bytes) => {
            if token_matches_bytes(null_tokens, bytes) {
                return Ok(None);
            }
            let bytes = if trim { bytes.trim_ascii() } else { bytes };
            if token_matches_bytes(null_tokens, bytes) {
                return Ok(None);
            }
            let text = std::str::from_utf8(bytes).map_err(|error| {
                DecodeError::InvalidRecord(format!("{label}: invalid UTF-8: {error}"))
            })?;
            Ok(Some(text.to_owned()))
        }
        RawField::Json(value) => match value {
            serde_json::Value::Null => Ok(None),
            serde_json::Value::String(text) => {
                if token_matches(null_tokens, text) {
                    return Ok(None);
                }
                let text = if trim { text.trim() } else { text.as_str() };
                if token_matches(null_tokens, text) {
                    return Ok(None);
                }
                Ok(Some(text.to_owned()))
            }
            serde_json::Value::Number(number) => Ok(Some(number.to_string())),
            serde_json::Value::Bool(flag) => Ok(Some(flag.to_string())),
            other => Err(DecodeError::InvalidRecord(format!(
                "{label}: expected a scalar value, found {}",
                json_kind(other)
            ))),
        },
    }
}

fn binary_value(
    raw: RawField<'_>,
    null_tokens: &[String],
    trim: bool,
    label: &str,
) -> Result<Option<Vec<u8>>, DecodeError> {
    match raw {
        RawField::Missing => Ok(None),
        RawField::Bytes(bytes) => {
            if token_matches_bytes(null_tokens, bytes) {
                return Ok(None);
            }
            let bytes = if trim { bytes.trim_ascii() } else { bytes };
            if token_matches_bytes(null_tokens, bytes) {
                return Ok(None);
            }
            Ok(Some(bytes.to_vec()))
        }
        RawField::Json(value) => match value {
            serde_json::Value::Null => Ok(None),
            serde_json::Value::String(text) => {
                if token_matches(null_tokens, text) {
                    return Ok(None);
                }
                let text = if trim { text.trim() } else { text.as_str() };
                Ok(Some(text.as_bytes().to_vec()))
            }
            other => Err(DecodeError::InvalidRecord(format!(
                "{label}: expected a string or null, found {}",
                json_kind(other)
            ))),
        },
    }
}

fn json_kind(value: &serde_json::Value) -> &'static str {
    match value {
        serde_json::Value::Null => "null",
        serde_json::Value::Bool(_) => "boolean",
        serde_json::Value::Number(_) => "number",
        serde_json::Value::String(_) => "string",
        serde_json::Value::Array(_) => "array",
        serde_json::Value::Object(_) => "object",
    }
}

/// Decode a mapped timestamp into nanoseconds.
///
/// A `None` result means the source value was null or absent.
pub fn decode_timestamp(
    column: &TimestampColumn,
    raw: RawField<'_>,
    trim: bool,
    label: &str,
) -> Result<Option<i64>, DecodeError> {
    let Some(text) = text_value(raw, &column.null_values, trim, label)? else {
        return Ok(None);
    };
    let ns = crate::shared::normalization::parse_timestamp_ns(text.as_bytes(), column.encoding)
        .map_err(|error| DecodeError::InvalidRecord(format!("{label}: {error}")))?;
    Ok(Some(ns))
}

/// Decode one payload field value.
///
/// `Ok(None)` means the value is absent/null and the field is nullable.
pub fn decode_payload(
    column: &CompiledColumn,
    raw: RawField<'_>,
    trim: bool,
) -> Result<Option<Scalar>, DecodeError> {
    let label = column.name.as_str();
    if matches!(column.kind, FieldKind::Binary) {
        let Some(bytes) = binary_value(raw, &column.decode.null_values, trim, label)? else {
            return require_nullable(column, None);
        };
        let scalar = Scalar::Binary(bytes);
        column
            .field
            .check(&scalar)
            .map_err(|error| DecodeError::InvalidRecord(format!("{label}: {error}")))?;
        return Ok(Some(scalar));
    }
    let Some(text) = text_value(raw, &column.decode.null_values, trim, label)? else {
        return require_nullable(column, None);
    };
    let scalar = decode_text(column, &text)?;
    column
        .field
        .check(&scalar)
        .map_err(|error| DecodeError::InvalidRecord(format!("{label}: {error}")))?;
    Ok(Some(scalar))
}

fn require_nullable(
    column: &CompiledColumn,
    value: Option<Scalar>,
) -> Result<Option<Scalar>, DecodeError> {
    if column.nullable {
        Ok(value)
    } else if value.is_none() {
        Err(DecodeError::InvalidRecord(format!(
            "{}: missing required value",
            column.name
        )))
    } else {
        Ok(value)
    }
}

fn decode_text(column: &CompiledColumn, text: &str) -> Result<Scalar, DecodeError> {
    let label = column.name.as_str();
    if let Some(encoding) = column.decode.timestamp {
        let ns = crate::shared::normalization::parse_timestamp_ns(text.as_bytes(), encoding)
            .map_err(|error| DecodeError::InvalidRecord(format!("{label}: {error}")))?;
        return match column.kind {
            FieldKind::TimestampNs => Ok(Scalar::Timestamp(ns)),
            FieldKind::Int64 => Ok(Scalar::Signed(i128::from(ns))),
            FieldKind::UInt64 => {
                if ns < 0 {
                    Err(DecodeError::InvalidRecord(format!(
                        "{label}: timestamp {text:?} is negative"
                    )))
                } else {
                    Ok(Scalar::Unsigned(ns as u128))
                }
            }
            _ => Err(DecodeError::InvalidRecord(format!(
                "{label}: timestamp encoding requires a timestamp field"
            ))),
        };
    }
    if let Some(values) = &column.decode.map {
        let Some(mapped) = values.get(text) else {
            return Err(DecodeError::InvalidRecord(format!(
                "{label}: value {text:?} is not present in the declared mapping"
            )));
        };
        return column
            .field
            .parse_text(mapped)
            .map_err(|error| DecodeError::InvalidRecord(format!("{label}: {error}")));
    }
    if column.decode.abs || column.decode.multiplier.is_some() {
        return decode_transformed(column, text);
    }
    column
        .field
        .parse_text(text)
        .map_err(|error| DecodeError::InvalidRecord(format!("{label}: {error}")))
}

fn decode_transformed(column: &CompiledColumn, text: &str) -> Result<Scalar, DecodeError> {
    let label = column.name.as_str();
    match &column.kind {
        FieldKind::Decimal128 { precision, scale } | FieldKind::Decimal256 { precision, scale } => {
            let (mut coefficient, mut source_scale) = parse_exact_decimal(text)
                .map_err(|error| DecodeError::InvalidRecord(format!("{label}: {}", error.0)))?;
            if column.decode.abs && coefficient < i256::ZERO {
                coefficient = coefficient.checked_neg().ok_or_else(|| {
                    DecodeError::InvalidRecord(format!("{label}: decimal negation overflow"))
                })?;
            }
            if let Some((multiplier, multiplier_scale)) = &column.decode.multiplier {
                coefficient = coefficient.checked_mul(*multiplier).ok_or_else(|| {
                    DecodeError::TransformationFailure(format!(
                        "{label}: decimal multiplication overflow"
                    ))
                })?;
                source_scale = source_scale.checked_add(*multiplier_scale).ok_or_else(|| {
                    DecodeError::TransformationFailure(format!("{label}: decimal scale overflow"))
                })?;
            }
            let scaled = rescale_exact(coefficient, source_scale, *precision, *scale)
                .map_err(|error| DecodeError::InvalidRecord(format!("{label}: {}", error.0)))?;
            Ok(Scalar::Decimal(scaled))
        }
        FieldKind::Int8 | FieldKind::Int16 | FieldKind::Int32 | FieldKind::Int64 => {
            let mut value: i128 = text.trim().parse().map_err(|_| {
                DecodeError::InvalidRecord(format!(
                    "{label}: expected a signed integer, found {text:?}"
                ))
            })?;
            if column.decode.abs && value < 0 {
                value = value.checked_neg().ok_or_else(|| {
                    DecodeError::TransformationFailure(format!(
                        "{label}: integer negation overflow"
                    ))
                })?;
            }
            if let Some((multiplier, multiplier_scale)) = &column.decode.multiplier {
                let scaled = i256::from_i128(value)
                    .checked_mul(*multiplier)
                    .ok_or_else(|| {
                        DecodeError::TransformationFailure(format!(
                            "{label}: integer scaling overflow"
                        ))
                    })?;
                let scaled = rescale_exact(scaled, *multiplier_scale, 38, 0).map_err(|error| {
                    DecodeError::TransformationFailure(format!("{label}: {}", error.0))
                })?;
                value = scaled.to_i128().ok_or_else(|| {
                    DecodeError::TransformationFailure(format!("{label}: integer scaling overflow"))
                })?;
            }
            let (low, high) = match column.kind {
                FieldKind::Int8 => (i128::from(i8::MIN), i128::from(i8::MAX)),
                FieldKind::Int16 => (i128::from(i16::MIN), i128::from(i16::MAX)),
                FieldKind::Int32 => (i128::from(i32::MIN), i128::from(i32::MAX)),
                _ => (i128::from(i64::MIN), i128::from(i64::MAX)),
            };
            if value < low || value > high {
                return Err(DecodeError::InvalidRecord(format!(
                    "{label}: value {value} is outside the {} range",
                    column.kind.type_name()
                )));
            }
            Ok(Scalar::Signed(value))
        }
        other => Err(DecodeError::InvalidRecord(format!(
            "{label}: transformations are not supported for {}",
            other.type_name()
        ))),
    }
}

/// Decimal digit count used by diagnostics and precision validation.
pub fn precision_ok(value: i256, precision: u8) -> bool {
    decimal_digits(value) <= u32::from(precision)
}
