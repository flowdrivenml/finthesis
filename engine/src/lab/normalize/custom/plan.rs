//! Compiled execution plan for one user-defined canonical schema job.
//!
//! All schema resolution, type validation, source mapping and constant parsing
//! happens once, before any record is read. The record loop only performs
//! precomputed, typed operations.

use std::collections::BTreeMap;

use arrow_buffer::i256;

use crate::{
    historical::normalize::custom::config::{
        CustomJob, CustomOutput, MappingConversion, MappingEntry, ProfilePin, SchemaPin,
        SourceFormat, SourceOrdering, SourceSpec, StreamContext,
    },
    shared::{
        canonical_schema::{CanonicalField, CanonicalSchema, FieldKind, Scalar},
        error::{FinThesisError, Result},
        historical::IntegrityPolicy,
        io::container::SourceContainer,
        normalization::TimestampEncoding,
        persistence::config::ParquetResourceConfig,
    },
};

fn invalid(message: impl Into<String>) -> FinThesisError {
    FinThesisError::InvalidConfiguration(message.into())
}

#[derive(Debug, Clone)]
pub enum Extract {
    /// Source field resolved by name (CSV header or JSON path).
    Source(SourceKey),
    /// Constant value applied to every accepted record.
    Constant(Scalar),
    /// Nullable field with no mapping: every record stores null.
    Unmapped,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SourceKey {
    Name(String),
    Position(usize),
}

#[derive(Debug, Clone)]
pub struct Decode {
    pub timestamp: Option<TimestampEncoding>,
    pub multiplier: Option<(i256, u32)>,
    pub abs: bool,
    pub map: Option<BTreeMap<String, String>>,
    pub null_values: Vec<String>,
}

#[derive(Debug, Clone)]
pub struct CompiledColumn {
    pub field: CanonicalField,
    pub name: String,
    pub kind: FieldKind,
    pub nullable: bool,
    pub extract: Extract,
    pub decode: Decode,
}

#[derive(Debug, Clone)]
pub struct TimestampColumn {
    pub extract: Extract,
    pub encoding: TimestampEncoding,
    pub null_values: Vec<String>,
}

#[derive(Debug, Clone)]
pub struct CompiledPlan {
    pub job_id: u64,
    pub dataset_id: u64,
    pub instrument_namespace: Option<String>,
    pub schema: CanonicalSchema,
    pub schema_pin: SchemaPin,
    pub schema_fingerprint: String,
    pub profile: ProfilePin,
    pub stream: StreamContext,
    pub source: SourceSpec,
    pub ordering: SourceOrdering,
    pub trim: bool,
    pub columns: Vec<CompiledColumn>,
    pub event_timestamp: TimestampColumn,
    pub system_timestamp: Option<TimestampColumn>,
    pub output: CustomOutput,
    pub parquet: ParquetResourceConfig,
    pub policy: IntegrityPolicy,
}

impl CompiledPlan {
    /// Compile a job and verify its pinned profile fingerprint.
    pub fn compile(job: &CustomJob) -> Result<Self> {
        let plan = Self::compile_unpinned(job)?;
        let computed = plan.profile_fingerprint();
        if plan.profile.fingerprint != computed {
            return Err(invalid(format!(
                "profile '{}' fingerprint mismatch: pin {} but compiled {}",
                plan.profile.id, plan.profile.fingerprint, computed
            )));
        }
        Ok(plan)
    }

    /// Compile a job without verifying the profile fingerprint pin. Used by
    /// Forge validation to obtain the authoritative fingerprint of a profile.
    pub fn compile_unpinned(job: &CustomJob) -> Result<Self> {
        job.validate_document()?;
        let schema = job.schema()?;
        let null_tokens = job.null_tokens();

        let event_timestamp = compile_timestamp_mapping(
            job,
            "event_timestamp_ns",
            Some(job.timestamp_encoding),
            true,
            &null_tokens,
        )?
        .ok_or_else(|| invalid("mapping requires event_timestamp_ns"))?;
        let system_timestamp =
            compile_timestamp_mapping(job, "system_timestamp_ns", None, false, &null_tokens)?;

        let mut columns = Vec::with_capacity(schema.fields.len());
        for field in &schema.fields {
            columns.push(compile_payload_column(job, field, &null_tokens)?);
        }

        Ok(Self {
            job_id: job.job_id,
            dataset_id: job.dataset_id,
            instrument_namespace: job.instrument_namespace.clone(),
            schema_fingerprint: job.canonical_schema.fingerprint.clone(),
            schema_pin: job.canonical_schema.clone(),
            schema,
            profile: job.profile.clone(),
            stream: job.stream.clone(),
            source: job.source.clone(),
            ordering: job.source.ordering,
            trim: job.trim,
            columns,
            event_timestamp,
            system_timestamp,
            output: job.output.clone(),
            parquet: job.resources.parquet.clone(),
            policy: job.integrity_policy.clone(),
        })
    }

    pub fn source_format(&self) -> SourceFormat {
        self.source.format
    }

    pub fn container(&self) -> SourceContainer {
        self.source.container
    }

    /// Resolve named CSV columns against the actual header record.
    pub fn resolve_header(&mut self, headers: &[String]) -> Result<()> {
        if self.source.format != SourceFormat::Csv {
            return Err(invalid("header resolution requires a CSV source"));
        }
        let resolve = |extract: &mut Extract, label: &str| -> Result<()> {
            match extract {
                Extract::Source(SourceKey::Name(name)) => {
                    let index = headers.iter().position(|header| header == name).ok_or_else(|| {
                        invalid(format!(
                            "{label}: source column '{name}' was not found in the CSV header; available columns: {}",
                            headers.join(", ")
                        ))
                    })?;
                    *extract = Extract::Source(SourceKey::Position(index));
                }
                Extract::Source(SourceKey::Position(position)) => {
                    if *position >= headers.len() {
                        return Err(invalid(format!(
                            "{label}: source position {position} exceeds the {} CSV columns",
                            headers.len()
                        )));
                    }
                }
                _ => {}
            }
            Ok(())
        };
        let mut event = self.event_timestamp.extract.clone();
        resolve(&mut event, "mapping.event_timestamp_ns")?;
        self.event_timestamp.extract = event;
        if let Some(system) = &mut self.system_timestamp {
            let mut extract = system.extract.clone();
            resolve(&mut extract, "mapping.system_timestamp_ns")?;
            system.extract = extract;
        }
        for column in &mut self.columns {
            let label = format!("mapping.{}", column.name);
            resolve(&mut column.extract, &label)?;
        }
        Ok(())
    }
}

impl CompiledPlan {
    /// Deterministic SHA-256 fingerprint of the compiled normalization
    /// profile. It covers the profile identity, the canonical schema
    /// fingerprint and every compiled mapping/decode operation, but never
    /// job ids, destinations, stream context or runtime resources.
    pub fn profile_fingerprint(&self) -> String {
        fn extract_json(extract: &Extract) -> serde_json::Value {
            match extract {
                Extract::Source(SourceKey::Name(name)) => {
                    serde_json::json!({"kind": "source", "name": name})
                }
                Extract::Source(SourceKey::Position(position)) => {
                    serde_json::json!({"kind": "source", "position": position})
                }
                Extract::Constant(scalar) => serde_json::json!({
                    "kind": "constant",
                    "value": match scalar {
                        Scalar::Boolean(flag) => serde_json::json!(flag),
                        Scalar::Signed(number) => serde_json::json!(number.to_string()),
                        Scalar::Unsigned(number) => serde_json::json!(number.to_string()),
                        Scalar::Float(number) => serde_json::json!(format!("{number:?}")),
                        Scalar::Decimal(number) => serde_json::json!(number.to_string()),
                        Scalar::Text(text) => serde_json::json!(text),
                        Scalar::Binary(bytes) => serde_json::json!(bytes),
                        Scalar::Timestamp(ns) => serde_json::json!(ns.to_string()),
                    }
                }),
                Extract::Unmapped => serde_json::json!({"kind": "unmapped"}),
            }
        }
        fn timestamp_json(column: &TimestampColumn) -> serde_json::Value {
            serde_json::json!({
                "extract": extract_json(&column.extract),
                "encoding": format!("{:?}", column.encoding),
                "null_values": column.null_values,
            })
        }
        let columns: Vec<serde_json::Value> = self
            .columns
            .iter()
            .map(|column| {
                let map = column.decode.map.as_ref().map(|values| {
                    values
                        .iter()
                        .map(|(key, value)| serde_json::json!([key, value]))
                        .collect::<Vec<_>>()
                });
                serde_json::json!({
                    "name": column.name,
                    "type": column.kind.type_name(),
                    "nullable": column.nullable,
                    "extract": extract_json(&column.extract),
                    "timestamp": column.decode.timestamp.map(|encoding| format!("{encoding:?}")),
                    "multiplier": column.decode.multiplier.map(|(coefficient, scale)| {
                        serde_json::json!([coefficient.to_string(), scale])
                    }),
                    "abs": column.decode.abs,
                    "map": map,
                    "null_values": column.decode.null_values,
                })
            })
            .collect();
        let descriptor = serde_json::json!({
            "profile_id": self.profile.id,
            "canonical_schema_fingerprint": self.schema_fingerprint,
            "source": {
                "format": match self.source.format {
                    SourceFormat::Csv => "csv",
                    SourceFormat::Jsonl => "jsonl",
                },
                "container": format!("{:?}", self.source.container),
                "header": self.source.header,
                "delimiter": self.source.delimiter,
                "ordering": format!("{:?}", self.ordering),
            },
            "trim": self.trim,
            "event_timestamp": timestamp_json(&self.event_timestamp),
            "system_timestamp": self.system_timestamp.as_ref().map(timestamp_json),
            "columns": columns,
        });
        let bytes = serde_json::to_vec(&descriptor).unwrap_or_default();
        use sha2::{Digest, Sha256};
        let digest = Sha256::digest(&bytes);
        let mut text = String::with_capacity(digest.len() * 2);
        for byte in digest {
            text.push_str(&format!("{byte:02x}"));
        }
        text
    }
}

fn compile_timestamp_mapping(
    job: &CustomJob,
    canonical: &str,
    default_encoding: Option<TimestampEncoding>,
    required: bool,
    null_tokens: &[String],
) -> Result<Option<TimestampColumn>> {
    let Some(entry) = job.mapping.get(canonical) else {
        if required {
            return Err(invalid(format!("mapping requires {canonical}")));
        }
        return Ok(None);
    };
    if entry.constant.is_some() {
        return Err(invalid(format!(
            "mapping.{canonical}: envelope timestamps must be read from the source, not declared as constants"
        )));
    }
    if entry.multiplier.is_some() || entry.conversion.is_some() || entry.values.is_some() {
        return Err(invalid(format!(
            "mapping.{canonical}: timestamp mappings accept only source, position, encoding and null_values"
        )));
    }
    let encoding = entry
        .encoding
        .or(default_encoding)
        .ok_or_else(|| invalid(format!("mapping.{canonical}: missing timestamp encoding")))?;
    let null_values = entry
        .null_values
        .clone()
        .unwrap_or_else(|| null_tokens.to_vec());
    Ok(Some(TimestampColumn {
        extract: compile_extract(entry, &format!("mapping.{canonical}"))?,
        encoding,
        null_values,
    }))
}

fn compile_extract(entry: &MappingEntry, label: &str) -> Result<Extract> {
    if entry.constant.is_some() {
        return Err(invalid(format!(
            "{label}: a constant value is not valid for this mapping"
        )));
    }
    if let Some(source) = &entry.source {
        return Ok(Extract::Source(SourceKey::Name(source.clone())));
    }
    if let Some(position) = entry.position {
        return Ok(Extract::Source(SourceKey::Position(position as usize)));
    }
    Err(invalid(format!(
        "{label}: mapping requires source or position"
    )))
}

fn compile_payload_column(
    job: &CustomJob,
    field: &CanonicalField,
    null_tokens: &[String],
) -> Result<CompiledColumn> {
    let name = field.definition.name.clone();
    let label = format!("mapping.{name}");
    let Some(entry) = job.mapping.get(&name) else {
        if !field.definition.nullable {
            return Err(invalid(format!(
                "required canonical field '{name}' has no source mapping; map it explicitly or declare it nullable"
            )));
        }
        return Ok(CompiledColumn {
            field: field.clone(),
            name,
            kind: field.kind.clone(),
            nullable: field.definition.nullable,
            extract: Extract::Unmapped,
            decode: Decode {
                timestamp: None,
                multiplier: None,
                abs: false,
                map: None,
                null_values: null_tokens.to_vec(),
            },
        });
    };
    if job.source.format == SourceFormat::Jsonl && entry.position.is_some() {
        return Err(invalid(format!(
            "{label}: positional selection is only available for CSV sources"
        )));
    }
    if job.source.format == SourceFormat::Jsonl
        && entry.source.as_deref().is_some_and(str::is_empty)
    {
        return Err(invalid(format!("{label}: source field must not be empty")));
    }
    let null_values = entry
        .null_values
        .clone()
        .unwrap_or_else(|| null_tokens.to_vec());

    if let Some(value) = &entry.constant {
        if entry.encoding.is_some() && !matches!(field.kind, FieldKind::TimestampNs) {
            return Err(invalid(format!(
                "{label}: encoding is only valid for timestamp fields"
            )));
        }
        let literal = constant_literal(value, &label)?;
        let scalar = if let Some(encoding) = entry.encoding {
            let ns = parse_timestamp_literal(&literal, encoding, &label)?;
            match &field.kind {
                FieldKind::TimestampNs => Scalar::Timestamp(ns),
                FieldKind::Int64 => Scalar::Signed(i128::from(ns)),
                FieldKind::UInt64 => Scalar::Unsigned(ns.max(0) as u128),
                other => {
                    return Err(invalid(format!(
                        "{label}: encoding requires a timestamp_ns, int64 or uint64 field; found {}",
                        other.type_name()
                    )));
                }
            }
        } else {
            field.parse_text(&literal).map_err(|error| {
                invalid(format!("{label}: invalid constant {literal:?}: {error}"))
            })?
        };
        field.check(&scalar).map_err(|error| {
            invalid(format!(
                "{label}: constant violates {name} constraints: {error}"
            ))
        })?;
        return Ok(CompiledColumn {
            field: field.clone(),
            name,
            kind: field.kind.clone(),
            nullable: field.definition.nullable,
            extract: Extract::Constant(scalar),
            decode: Decode {
                timestamp: None,
                multiplier: None,
                abs: false,
                map: None,
                null_values,
            },
        });
    }

    let extract = compile_extract(entry, &label)?;
    if let Some(encoding) = entry.encoding {
        if !matches!(
            field.kind,
            FieldKind::TimestampNs | FieldKind::Int64 | FieldKind::UInt64
        ) {
            return Err(invalid(format!(
                "{label}: encoding requires a timestamp_ns, int64 or uint64 field; found {}",
                field.kind.type_name()
            )));
        }
        if matches!(field.kind, FieldKind::UInt64)
            && encoding == TimestampEncoding::Iso8601Nanoseconds
        {
            // ISO timestamps always yield non-negative nanoseconds; supported.
        }
    }
    let multiplier = match entry.multiplier.as_deref() {
        Some(text) => {
            if !field.kind.supports_multiplier() {
                return Err(invalid(format!(
                    "{label}: multiplier requires a decimal or signed integer field; found {}",
                    field.kind.type_name()
                )));
            }
            let (coefficient, scale) = crate::shared::canonical_schema::parse_exact_decimal(text)
                .map_err(|error| {
                invalid(format!("{label}: invalid multiplier: {}", error.0))
            })?;
            Some((coefficient, scale))
        }
        None => None,
    };
    let mut map = None;
    let mut abs = false;
    match entry.conversion {
        Some(MappingConversion::Abs) => {
            if !matches!(
                field.kind,
                FieldKind::Decimal128 { .. }
                    | FieldKind::Decimal256 { .. }
                    | FieldKind::Int8
                    | FieldKind::Int16
                    | FieldKind::Int32
                    | FieldKind::Int64
            ) {
                return Err(invalid(format!(
                    "{label}: abs conversion requires a decimal or signed integer field; found {}",
                    field.kind.type_name()
                )));
            }
            abs = true;
        }
        Some(MappingConversion::Map) => {
            if !matches!(field.kind, FieldKind::String | FieldKind::Enum { .. }) {
                return Err(invalid(format!(
                    "{label}: map conversion requires a string or enum field; found {}",
                    field.kind.type_name()
                )));
            }
            let values = entry.values.clone().expect("validated map values");
            for (source, target) in &values {
                field.parse_text(target).map_err(|error| {
                    invalid(format!(
                        "{label}: map target {source:?} -> {target:?} is incompatible with {name}: {error}"
                    ))
                })?;
            }
            map = Some(values);
        }
        None => {}
    }
    Ok(CompiledColumn {
        field: field.clone(),
        name,
        kind: field.kind.clone(),
        nullable: field.definition.nullable,
        extract,
        decode: Decode {
            timestamp: entry.encoding,
            multiplier,
            abs,
            map,
            null_values,
        },
    })
}

fn constant_literal(value: &serde_json::Value, label: &str) -> Result<String> {
    match value {
        serde_json::Value::String(text) => Ok(text.clone()),
        serde_json::Value::Bool(flag) => Ok(flag.to_string()),
        serde_json::Value::Number(number) => Ok(number.to_string()),
        _ => Err(invalid(format!(
            "{label}: constant must be a string, number or boolean literal"
        ))),
    }
}

fn parse_timestamp_literal(literal: &str, encoding: TimestampEncoding, label: &str) -> Result<i64> {
    crate::shared::normalization::parse_timestamp_ns(literal.as_bytes(), encoding).map_err(
        |error| {
            invalid(format!(
                "{label}: invalid constant timestamp {literal:?}: {error}"
            ))
        },
    )
}
