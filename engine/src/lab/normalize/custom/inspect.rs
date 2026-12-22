//! Bounded, authoritative recording inspection performed by the Engine.
//!
//! Registration and profile preparation need the recording's content
//! fingerprint and physical structure. The Engine reads the raw bytes once:
//! it hashes the complete stream and samples a bounded prefix for structure
//! evidence. Forge never opens, parses, scans or hashes recording payloads.

use std::{fs, io::Read, path::Path};

use serde::Deserialize;
use sha2::{Digest, Sha256};

use crate::{
    historical::normalize::custom::config::SourceFormat,
    shared::{
        error::{FinThesisError, Result},
        io::{
            container::SourceContainer,
            source::{JsonlDecoder, JsonlError, with_validated_source_reader},
        },
    },
};

fn invalid(message: impl Into<String>) -> FinThesisError {
    FinThesisError::InvalidConfiguration(message.into())
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RecordingInspectRequest {
    pub path: String,
    pub format: SourceFormat,
    #[serde(default = "default_container")]
    pub container: SourceContainer,
    #[serde(default)]
    pub member: Option<String>,
    /// Expected header presence for CSV structure sampling.
    #[serde(default)]
    pub header: Option<bool>,
    #[serde(default)]
    pub delimiter: Option<String>,
    /// Bounded number of records used for structure evidence.
    #[serde(default)]
    pub sample_records: Option<u32>,
}

fn default_container() -> SourceContainer {
    SourceContainer::Plain
}

const MAX_SAMPLE_FIELDS: usize = 64;
const DEFAULT_SAMPLE_RECORDS: usize = 8;

/// Structured evidence for one user recording.
#[derive(Debug, serde::Serialize)]
pub struct RecordingEvidence {
    pub path: String,
    pub sha256: String,
    pub size_bytes: u64,
    pub format: &'static str,
    pub container: &'static str,
    pub member: Option<String>,
    pub header: Option<bool>,
    pub delimiter: Option<String>,
    /// CSV header names or JSONL field paths in first-seen order.
    pub columns: Vec<String>,
    pub sample_records: u64,
    pub warnings: Vec<String>,
}

/// Inspect one recording: full-stream digest plus bounded structure evidence.
pub fn inspect_recording(request: &RecordingInspectRequest) -> Result<RecordingEvidence> {
    let path = Path::new(&request.path);
    let metadata = fs::metadata(path).map_err(|error| FinThesisError::SourceOpen {
        path: path.to_path_buf(),
        source: error,
    })?;
    if !metadata.is_file() {
        return Err(invalid(format!(
            "recording is not a regular file: {}",
            path.display()
        )));
    }
    if let Some(delimiter) = &request.delimiter
        && (delimiter.len() != 1 || !delimiter.is_ascii())
    {
        return Err(invalid("delimiter must be a single ASCII character"));
    }
    if request.format == SourceFormat::Jsonl
        && (request.header.is_some() || request.delimiter.is_some())
    {
        return Err(invalid(
            "JSONL recordings do not accept header or delimiter settings",
        ));
    }
    if matches!(
        request.container,
        SourceContainer::Zip | SourceContainer::TarGzip
    ) && request
        .member
        .as_deref()
        .is_none_or(|member| member.trim().is_empty())
    {
        return Err(invalid(
            "archive recordings require an explicit member name",
        ));
    }
    if request.container == SourceContainer::Plain && request.member.is_some() {
        return Err(invalid(
            "a plain recording does not select an archive member",
        ));
    }

    let sample_records = request
        .sample_records
        .map(|value| value as usize)
        .unwrap_or(DEFAULT_SAMPLE_RECORDS)
        .clamp(0, 64);
    let delimiter_byte = request
        .delimiter
        .as_deref()
        .and_then(|value| value.as_bytes().first().copied())
        .unwrap_or(b',');
    let header = request.header.unwrap_or(true);

    let mut hasher = Sha256::new();
    let mut bytes: u64 = 0;
    let mut sample: Option<SampledStructure> = None;
    let mut warnings: Vec<String> = Vec::new();
    with_validated_source_reader(
        path,
        request.container,
        request.member.as_deref(),
        |reader| {
            let mut counting = HashingReader {
                inner: reader,
                hasher: &mut hasher,
                bytes: &mut bytes,
            };
            sample = Some(match request.format {
                SourceFormat::Csv => sample_csv(
                    &mut counting,
                    header,
                    delimiter_byte,
                    sample_records,
                    &mut warnings,
                )?,
                SourceFormat::Jsonl => {
                    sample_jsonl(path, &mut counting, sample_records, &mut warnings)?
                }
            });
            // The digest covers the complete stream, not only the sampled
            // prefix: drain every remaining byte through the hashing reader.
            std::io::copy(&mut counting, &mut std::io::sink()).map_err(|error| {
                FinThesisError::SourceRead {
                    path: path.to_path_buf(),
                    source: error,
                }
            })?;
            Ok(())
        },
    )?;
    let sample = sample.expect("structure sample recorded");
    Ok(RecordingEvidence {
        path: path.to_string_lossy().into_owned(),
        sha256: hex_digest(&hasher),
        size_bytes: bytes,
        format: match request.format {
            SourceFormat::Csv => "csv",
            SourceFormat::Jsonl => "jsonl",
        },
        container: crate::historical::normalize::custom::manifest::container_code(
            request.container,
        ),
        member: request.member.clone(),
        header: request.header,
        delimiter: request.delimiter.clone(),
        columns: sample.columns,
        sample_records: sample.records,
        warnings,
    })
}

struct HashingReader<'a> {
    inner: &'a mut dyn Read,
    hasher: &'a mut Sha256,
    bytes: &'a mut u64,
}

impl Read for HashingReader<'_> {
    fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        let count = self.inner.read(buf)?;
        self.hasher.update(&buf[..count]);
        *self.bytes += count as u64;
        Ok(count)
    }
}

fn hex_digest(hasher: &Sha256) -> String {
    let digest = hasher.clone().finalize();
    let mut text = String::with_capacity(digest.len() * 2);
    for byte in digest {
        text.push_str(&format!("{byte:02x}"));
    }
    text
}

struct SampledStructure {
    columns: Vec<String>,
    records: u64,
}

fn sample_csv(
    reader: &mut dyn Read,
    header: bool,
    delimiter: u8,
    sample_records: usize,
    warnings: &mut Vec<String>,
) -> Result<SampledStructure> {
    let mut reader = csv::ReaderBuilder::new()
        .has_headers(header)
        .delimiter(delimiter)
        .from_reader(reader);
    let mut columns = Vec::new();
    let mut records: u64 = 0;
    if header {
        let headers = reader
            .byte_headers()
            .map_err(|error| invalid(format!("failed to read CSV header: {error}")))?;
        for field in headers.iter() {
            let name = std::str::from_utf8(field)
                .map_err(|error| invalid(format!("CSV header is not valid UTF-8: {error}")))?;
            if columns.len() < MAX_SAMPLE_FIELDS {
                columns.push(name.to_owned());
            }
        }
        if columns.len() >= MAX_SAMPLE_FIELDS {
            warnings.push(format!(
                "field inspection is limited to {MAX_SAMPLE_FIELDS} columns"
            ));
        }
        if columns.iter().any(|name| name.trim().is_empty()) {
            warnings.push("CSV has empty header names".to_owned());
        }
        let unique = columns
            .iter()
            .cloned()
            .collect::<std::collections::BTreeSet<_>>();
        if unique.len() != columns.len() {
            warnings
                .push("CSV has duplicate header names; use positions to disambiguate".to_owned());
        }
    }
    for record in reader.byte_records().take(sample_records) {
        let record = record.map_err(|error| invalid(format!("invalid CSV record: {error}")))?;
        records += 1;
        if !header && columns.len() < MAX_SAMPLE_FIELDS && record.len() > columns.len() {
            for index in columns.len()..record.len().min(MAX_SAMPLE_FIELDS) {
                columns.push(format!("column_{}", index + 1));
            }
        }
    }
    Ok(SampledStructure { columns, records })
}

fn sample_jsonl(
    path: &Path,
    reader: &mut dyn Read,
    sample_records: usize,
    warnings: &mut Vec<String>,
) -> Result<SampledStructure> {
    let mut decoder = JsonlDecoder::new(reader);
    let mut seen = std::collections::BTreeSet::new();
    let mut columns = Vec::new();
    let mut records: u64 = 0;
    for _ in 0..sample_records {
        match decoder.next_json() {
            Ok(Some(value)) => {
                records += 1;
                collect_paths(&value, String::new(), &mut seen, &mut columns, warnings);
            }
            Ok(None) => break,
            Err(JsonlError::Record(error)) => {
                return Err(invalid(format!(
                    "malformed JSONL record while sampling structure: {error}"
                )));
            }
            Err(JsonlError::Source(error)) => {
                return Err(FinThesisError::SourceRead {
                    path: path.to_path_buf(),
                    source: error,
                });
            }
        }
    }
    Ok(SampledStructure { columns, records })
}

fn collect_paths(
    value: &serde_json::Value,
    prefix: String,
    seen: &mut std::collections::BTreeSet<String>,
    columns: &mut Vec<String>,
    warnings: &mut Vec<String>,
) {
    if columns.len() >= MAX_SAMPLE_FIELDS {
        if !warnings
            .iter()
            .any(|warning| warning.contains("limited to"))
        {
            warnings.push(format!(
                "field inspection is limited to {MAX_SAMPLE_FIELDS} paths"
            ));
        }
        return;
    }
    match value {
        serde_json::Value::Object(map) => {
            for (key, nested) in map {
                let path = if prefix.is_empty() {
                    key.clone()
                } else {
                    format!("{prefix}.{key}")
                };
                if nested.is_object() {
                    collect_paths(nested, path, seen, columns, warnings);
                } else if seen.insert(path.clone()) {
                    columns.push(path);
                }
            }
        }
        _ => {
            if seen.insert(prefix.clone()) {
                columns.push(prefix);
            }
        }
    }
}

/// Serialized inspection response.
pub fn inspect_recording_response(request: &RecordingInspectRequest) -> Result<String> {
    let evidence = inspect_recording(request)?;
    serde_json::to_string_pretty(&evidence).map_err(|error| invalid(error.to_string()))
}
