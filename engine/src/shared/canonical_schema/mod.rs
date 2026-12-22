//! User-defined canonical event schema definitions, validation and compilation.
//!
//! A canonical schema is a declarative description of the payload columns of a
//! canonical event. It is independent of any provider, file format or
//! normalization profile. The common event envelope stays managed by FinThesis.

mod model;
mod validate;
mod value;

#[cfg(feature = "parquet")]
pub use model::arrow_data_type;
pub use model::{
    CanonicalField, CanonicalSchema, CanonicalSchemaDocument, DECIMAL128_MAX_PRECISION,
    ENVELOPE_COLUMNS, ENVELOPE_FIELDS, EnvelopeColumn, FieldDefinition, FieldKind, MAX_FIELDS,
    MAX_NAME_LEN, MAX_PRECISION, RESERVED_SCHEMA_IDS, SCHEMA_DOCUMENT_VERSION, SchemaError,
    SchemaHeader, SchemaIssue, canonical_document_json, envelope_context_fields,
    envelope_source_fields, fingerprint_document,
};
pub use validate::compare_scalars;
pub use value::{DecimalParseError, Scalar, decimal_digits, parse_exact_decimal, rescale_exact};

#[cfg(test)]
mod tests {
    use super::*;

    const FUNDING_RATE: &str = r#"
schema_version = 1

[schema]
id = "funding_rate"
version = 1
description = "Historical perpetual funding observations"

[[fields]]
name = "funding_rate"
type = "decimal"
precision = 38
scale = 18
nullable = false
unit = "ratio"

[[fields]]
name = "mark_price"
type = "decimal"
precision = 38
scale = 18
nullable = true
unit = "quote_price"
minimum = "0"

[[fields]]
name = "next_funding_timestamp_ns"
type = "timestamp_ns"
nullable = true
unit = "nanoseconds"
"#;

    fn schema(text: &str) -> CanonicalSchema {
        CanonicalSchema::parse_toml(text).expect("valid schema")
    }

    fn issues(text: &str) -> Vec<SchemaIssue> {
        CanonicalSchema::parse_toml(text)
            .expect_err("schema must be rejected")
            .issues
    }

    fn assert_code(text: &str, code: &str) {
        let found = issues(text);
        assert!(
            found.iter().any(|issue| issue.code == code),
            "expected {code}, found {found:?}"
        );
    }

    #[test]
    fn compiles_funding_rate_schema() {
        let compiled = schema(FUNDING_RATE);
        assert_eq!(compiled.id, "funding_rate");
        assert_eq!(compiled.version, 1);
        assert_eq!(compiled.reference(), "funding_rate@1");
        assert_eq!(compiled.fields.len(), 3);
        assert_eq!(
            compiled.field("funding_rate").unwrap().kind,
            FieldKind::Decimal128 {
                precision: 38,
                scale: 18
            }
        );
        assert!(compiled.field("mark_price").unwrap().definition.nullable);
        assert_eq!(
            compiled.field("next_funding_timestamp_ns").unwrap().kind,
            FieldKind::TimestampNs
        );
    }

    #[test]
    fn fingerprint_is_deterministic_and_sensitive() {
        let first = schema(FUNDING_RATE).fingerprint();
        let second = schema(FUNDING_RATE).fingerprint();
        assert_eq!(first, second);
        assert_eq!(first.len(), 64);

        let changed = FUNDING_RATE.replace("unit = \"ratio\"", "unit = \"percent\"");
        assert_ne!(first, schema(&changed).fingerprint());
        let upgraded = FUNDING_RATE.replace("\nversion = 1\n", "\nversion = 2\n");
        assert_ne!(first, schema(&upgraded).fingerprint());
    }

    #[test]
    fn fingerprint_normalizes_type_aliases_and_omitted_defaults() {
        let minimal = r#"
schema_version = 1
[schema]
id = "alias"
version = 1
[[fields]]
name = "value"
type = "decimal"
precision = 20
scale = 4
"#;
        let explicit = r#"
schema_version = 1
[schema]
id = "alias"
version = 1
[[fields]]
name = "value"
type = "decimal128"
precision = 20
scale = 4
nullable = false
"#;
        let first = schema(minimal);
        let second = schema(explicit);
        assert_eq!(first.fingerprint(), second.fingerprint());
        // The normalized document is identical for both spellings.
        assert_eq!(
            canonical_document_json(first.document()),
            canonical_document_json(second.document())
        );
        let documented = minimal.replace(
            "\nversion = 1\n",
            "\nversion = 1\ndescription = \"declared semantics\"\n",
        );
        assert_ne!(first.fingerprint(), schema(&documented).fingerprint());
        let wider = minimal.replace("scale = 4", "scale = 6");
        assert_ne!(first.fingerprint(), schema(&wider).fingerprint());
    }

    #[test]
    fn rejects_duplicate_field() {
        let text = r#"
schema_version = 1
[schema]
id = "dup"
version = 1
[[fields]]
name = "value"
type = "float64"
[[fields]]
name = "value"
type = "float64"
"#;
        assert_code(text, "duplicate_field");
    }

    #[test]
    fn rejects_reserved_envelope_field() {
        for reserved in ENVELOPE_FIELDS {
            let text = format!(
                "schema_version = 1\n[schema]\nid = \"x\"\nversion = 1\n[[fields]]\nname = \"{reserved}\"\ntype = \"int64\"\n"
            );
            assert_code(&text, "reserved_field");
        }
    }

    #[test]
    fn rejects_unsupported_type_without_string_fallback() {
        let text = r#"
schema_version = 1
[schema]
id = "x"
version = 1
[[fields]]
name = "value"
type = "uuid"
"#;
        assert_code(text, "unsupported_type");
    }

    #[test]
    fn rejects_invalid_decimal_precision_and_scale() {
        let precision = r#"
schema_version = 1
[schema]
id = "x"
version = 1
[[fields]]
name = "value"
type = "decimal"
precision = 77
scale = 2
"#;
        assert_code(precision, "invalid_decimal_precision");

        let scale = r#"
schema_version = 1
[schema]
id = "x"
version = 1
[[fields]]
name = "value"
type = "decimal"
precision = 18
scale = 19
"#;
        assert_code(scale, "invalid_decimal_scale");
    }

    #[test]
    fn wide_decimals_use_decimal256() {
        let text = r#"
schema_version = 1
[schema]
id = "wide"
version = 1
[[fields]]
name = "value"
type = "decimal"
precision = 60
scale = 24
"#;
        let compiled = schema(text);
        assert_eq!(
            compiled.field("value").unwrap().kind,
            FieldKind::Decimal256 {
                precision: 60,
                scale: 24
            }
        );
    }

    #[test]
    fn rejects_empty_schema_and_bad_identifier() {
        assert_code(
            "schema_version = 1\n[schema]\nid = \"empty\"\nversion = 1\n",
            "empty_schema",
        );
        assert_code(
            "schema_version = 1\n[schema]\nid = \"Bad-Id\"\nversion = 1\n[[fields]]\nname=\"v\"\ntype=\"int64\"\n",
            "invalid_schema_id",
        );
        assert_code(
            "schema_version = 1\n[schema]\nid = \"trade\"\nversion = 1\n[[fields]]\nname=\"v\"\ntype=\"int64\"\n",
            "reserved_schema_id",
        );
        assert_code(
            "schema_version = 1\n[schema]\nid = \"x\"\nversion = 0\n[[fields]]\nname=\"v\"\ntype=\"int64\"\n",
            "invalid_schema_version",
        );
    }

    #[test]
    fn rejects_invalid_enum_and_duplicate_values() {
        let text = r#"
schema_version = 1
[schema]
id = "x"
version = 1
[[fields]]
name = "side"
type = "enum"
"#;
        assert_code(text, "invalid_enum");

        let text = r#"
schema_version = 1
[schema]
id = "x"
version = 1
[[fields]]
name = "side"
type = "enum"
values = ["buy", "buy"]
"#;
        assert_code(text, "invalid_enum");
    }

    #[test]
    fn rejects_invalid_constraints() {
        let text = r#"
schema_version = 1
[schema]
id = "x"
version = 1
[[fields]]
name = "value"
type = "decimal"
precision = 20
scale = 4
minimum = "10"
maximum = "1"
"#;
        assert_code(text, "invalid_constraint");

        let text = r#"
schema_version = 1
[schema]
id = "x"
version = 1
[[fields]]
name = "value"
type = "string"
positive = true
"#;
        assert_code(text, "invalid_constraint");

        let text = r#"
schema_version = 1
[schema]
id = "x"
version = 1
[[fields]]
name = "value"
type = "float64"
minimum = "abc"
"#;
        assert_code(text, "invalid_constraint");
    }

    #[test]
    fn rejects_incompatible_default_and_wrong_type_attributes() {
        let text = r#"
schema_version = 1
[schema]
id = "x"
version = 1
[[fields]]
name = "value"
type = "uint64"
default = "-1"
"#;
        assert_code(text, "invalid_default");

        let text = r#"
schema_version = 1
[schema]
id = "x"
version = 1
[[fields]]
name = "value"
type = "uint64"
minimum = "-5"
"#;
        assert_code(text, "invalid_constraint");

        let text = r#"
schema_version = 1
[schema]
id = "x"
version = 1
[[fields]]
name = "value"
type = "int64"
precision = 10
"#;
        assert_code(text, "invalid_type_attribute");
    }

    #[test]
    fn validates_values_against_declared_constraints() {
        let compiled = schema(FUNDING_RATE);
        let rate = compiled.field("funding_rate").unwrap();
        assert!(rate.parse_text("0.000100000000000000").is_ok());
        assert!(rate.parse_text("-0.0001").is_ok());
        assert!(rate.parse_text("1.0000000000000000001").is_err());

        let mark = compiled.field("mark_price").unwrap();
        assert!(mark.parse_text("65000.5").is_ok());
        assert!(mark.parse_text("-1").is_err());
    }

    #[test]
    fn exact_decimal_parsing_rejects_inexact_rounding() {
        let (coefficient, scale) = parse_exact_decimal("0.000123456789012345678").unwrap();
        assert_eq!(scale, 21);
        assert_eq!(coefficient.to_string(), "123456789012345678");

        let (coefficient, scale) = parse_exact_decimal("1.5e-3").unwrap();
        assert_eq!(scale, 4);
        assert_eq!(coefficient.to_string(), "15");

        assert!(parse_exact_decimal("1.2.3").is_err());
        assert!(parse_exact_decimal("abc").is_err());

        // 38 digit coefficient exceeds i128's 38 digit limit only above 10^38.
        assert!(rescale_exact(coefficient, scale, 4, 2).is_err());
    }

    #[cfg(feature = "parquet")]
    #[test]
    fn arrow_schema_maps_every_supported_type() {
        let text = r#"
schema_version = 1
[schema]
id = "types"
version = 1
[[fields]]
name = "flag"
type = "bool"
[[fields]]
name = "count"
type = "uint32"
[[fields]]
name = "size"
type = "int16"
[[fields]]
name = "ratio"
type = "float32"
[[fields]]
name = "amount"
type = "decimal"
precision = 38
scale = 18
[[fields]]
name = "wide"
type = "decimal"
precision = 60
scale = 20
[[fields]]
name = "label"
type = "string"
[[fields]]
name = "side"
type = "enum"
values = ["buy", "sell"]
[[fields]]
name = "blob"
type = "binary"
[[fields]]
name = "when"
type = "timestamp_ns"
"#;
        let compiled = schema(text);
        let arrow = compiled.arrow_schema();
        let names: Vec<&str> = arrow.fields().iter().map(|f| f.name().as_str()).collect();
        assert_eq!(
            names,
            vec![
                "event_timestamp_ns",
                "system_timestamp_ns",
                "exchange",
                "instrument_id",
                "symbol",
                "stream_id",
                "flag",
                "count",
                "size",
                "ratio",
                "amount",
                "wide",
                "label",
                "side",
                "blob",
                "when",
            ]
        );
        use arrow_schema::{DataType, TimeUnit};
        assert_eq!(
            arrow
                .field_with_name("event_timestamp_ns")
                .unwrap()
                .data_type(),
            &DataType::Int64
        );
        assert_eq!(
            arrow.field_with_name("amount").unwrap().data_type(),
            &DataType::Decimal128(38, 18)
        );
        assert_eq!(
            arrow.field_with_name("wide").unwrap().data_type(),
            &DataType::Decimal256(60, 20)
        );
        assert_eq!(
            arrow.field_with_name("when").unwrap().data_type(),
            &DataType::Timestamp(TimeUnit::Nanosecond, None)
        );
        assert_eq!(
            arrow.field_with_name("side").unwrap().data_type(),
            &DataType::Utf8
        );
    }
}
