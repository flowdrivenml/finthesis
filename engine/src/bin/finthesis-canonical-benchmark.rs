//! Benchmarks for user-defined canonical schemas and the built-in trade path.
//!
//! Each case runs in a fresh child process so peak resident memory belongs to
//! that case. No synthetic results are produced without measuring them.

use std::{
    collections::BTreeMap,
    fs,
    path::{Path, PathBuf},
    process::Command,
    time::Instant,
};

use finthesis_engine::{
    historical::normalize::{
        custom::{
            config::{
                CustomJob, CustomOutput, MappingEntry, ProfilePin, SchemaPin, SourceFormat,
                SourceOrdering, SourceSpec, StreamContext,
            },
            decode::{RawField, decode_payload, decode_timestamp},
            execute_custom_job,
            integrity::IntegrityRecorder,
            merge::{CanonicalMergeJob, execute_canonical_merge},
            plan::{CompiledPlan, Extract, SourceKey},
            verify::verify_custom_publication,
        },
        parquet::{ParquetTradeWriter, trade_schema},
    },
    shared::{
        canonical_schema::{
            CanonicalSchema, CanonicalSchemaDocument, FieldDefinition, SchemaHeader,
        },
        domain::canonical::{EventEnvelope, Exchange, Trade, TradeSide},
        historical::{IntegrityPolicy, ResourceConfig, limits::NormalizationLimits},
        io::source::{JsonlDecoder, with_validated_source_reader},
        normalization::{TimestampEncoding, parse_decimal},
        persistence::config::ParquetResourceConfig,
        validation::IntegrityObservationTrace,
    },
};
use serde_json::json;

struct Temporary(PathBuf);

impl Temporary {
    fn new(label: &str) -> Self {
        let unique = format!(
            "finthesis-canonical-benchmark-{label}-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|duration| duration.as_nanos())
                .unwrap_or(0)
        );
        let path = std::env::temp_dir().join(unique);
        fs::create_dir_all(&path).expect("create benchmark directory");
        Self(path)
    }
}

impl Drop for Temporary {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn peak_rss_bytes() -> Option<u64> {
    let status = fs::read_to_string("/proc/self/status").ok()?;
    for line in status.lines() {
        if let Some(rest) = line.strip_prefix("VmHWM:") {
            let kilo = rest.split_whitespace().next()?.parse::<u64>().ok()?;
            return Some(kilo * 1024);
        }
    }
    None
}

fn strict_policy() -> IntegrityPolicy {
    let rule = json!({"action": "fail", "max_count": 0, "max_rate": null, "minimum_samples": 0, "windows": {}});
    serde_json::from_value(json!({
        "enabled": true,
        "parse_failure": rule,
        "invalid_record": rule,
        "sequence_gap": rule,
        "timestamp_regression": rule,
        "missing_snapshot": rule,
        "invalid_book": rule,
        "transformation_failure": rule,
    }))
    .expect("strict policy")
}

fn resources(root: &Path) -> ResourceConfig {
    ResourceConfig {
        normalization_limits: NormalizationLimits::default(),
        workers: 1,
        memory_budget_bytes: 1 << 30,
        scratch_path: root.join("scratch"),
        scratch_budget_bytes: 1 << 30,
        parquet: ParquetResourceConfig {
            row_group_target_bytes: 64 * 1024 * 1024,
            file_target_bytes: 256 * 1024 * 1024,
        },
    }
}

fn field(name: &str, field_type: &str, nullable: bool) -> FieldDefinition {
    FieldDefinition {
        name: name.to_owned(),
        field_type: field_type.to_owned(),
        precision: None,
        scale: None,
        values: None,
        nullable,
        unit: None,
        description: None,
        minimum: None,
        maximum: None,
        positive: None,
        non_negative: None,
        finite: None,
        default: None,
    }
}

fn decimal(name: &str, nullable: bool) -> FieldDefinition {
    FieldDefinition {
        name: name.to_owned(),
        field_type: "decimal".to_owned(),
        precision: Some(38),
        scale: Some(18),
        values: None,
        nullable,
        unit: None,
        description: None,
        minimum: None,
        maximum: None,
        positive: None,
        non_negative: None,
        finite: None,
        default: None,
    }
}

fn schema(id: &str, fields: Vec<FieldDefinition>) -> CanonicalSchema {
    CanonicalSchema::from_document(CanonicalSchemaDocument {
        schema_version: 1,
        schema: SchemaHeader {
            id: id.to_owned(),
            version: 1,
            description: None,
        },
        fields,
    })
    .expect("benchmark schema")
}

fn mapping_entry(source: &str) -> MappingEntry {
    MappingEntry {
        source: Some(source.to_owned()),
        position: None,
        constant: None,
        encoding: None,
        multiplier: None,
        conversion: None,
        values: None,
        null_values: None,
    }
}

struct Case {
    name: &'static str,
    description: &'static str,
    schema: CanonicalSchema,
    columns: Vec<(String, String)>, // (canonical name, source column name)
    row: Box<dyn Fn(u64) -> String>,
}

fn cases() -> Vec<Case> {
    let mut all = Vec::new();
    all.push(Case {
        name: "narrow",
        description: "one decimal payload field",
        schema: schema("bench_narrow", vec![decimal("value", false)]),
        columns: vec![("value".into(), "value".into())],
        row: Box::new(|index| format!("{},0.{:018}", timestamp(index), index % 1000)),
    });
    all.push(Case {
        name: "decimal_heavy",
        description: "five exact Decimal128(38,18) fields",
        schema: schema(
            "bench_decimal",
            (0..5).map(|i| decimal(&format!("d{i}"), false)).collect(),
        ),
        columns: (0..5).map(|i| (format!("d{i}"), format!("d{i}"))).collect(),
        row: Box::new(|index| {
            let values: Vec<String> = (0..5)
                .map(|column| format!("0.{:016}{}", index % 10_000_000, column))
                .collect();
            format!("{},{}", timestamp(index), values.join(","))
        }),
    });
    all.push(Case {
        name: "numeric_heavy",
        description: "int64, uint64, int32, uint32, float64, float32",
        schema: schema(
            "bench_numeric",
            vec![
                field("i64", "int64", false),
                field("u64", "uint64", false),
                field("i32", "int32", false),
                field("u32", "uint32", false),
                field("f64", "float64", false),
                field("f32", "float32", false),
            ],
        ),
        columns: vec![
            ("i64".into(), "i64".into()),
            ("u64".into(), "u64".into()),
            ("i32".into(), "i32".into()),
            ("u32".into(), "u32".into()),
            ("f64".into(), "f64".into()),
            ("f32".into(), "f32".into()),
        ],
        row: Box::new(|index| {
            [
                timestamp(index).to_string(),
                (-(index as i64)).to_string(),
                index.to_string(),
                (index % 100_000).to_string(),
                (index % 1_000_000).to_string(),
                format!("{}.25", index % 100_000),
                format!("{}.5", index % 10_000),
            ]
            .join(",")
        }),
    });
    all.push(Case {
        name: "nullable_fields",
        description: "six nullable fields, every other record empty",
        schema: schema(
            "bench_nullable",
            vec![
                decimal("d0", true),
                decimal("d1", true),
                field("i0", "int64", true),
                field("i1", "int64", true),
                field("s0", "string", true),
                field("s1", "string", true),
            ],
        ),
        columns: vec![
            ("d0".into(), "d0".into()),
            ("d1".into(), "d1".into()),
            ("i0".into(), "i0".into()),
            ("i1".into(), "i1".into()),
            ("s0".into(), "s0".into()),
            ("s1".into(), "s1".into()),
        ],
        row: Box::new(|index| {
            if index % 2 == 0 {
                format!(
                    "{},0.{:018},1.{:018},-1,42,label-{},text-{}",
                    timestamp(index),
                    index % 1000,
                    index % 100,
                    index % 97,
                    index % 89
                )
            } else {
                format!("{},,,,,,", timestamp(index))
            }
        }),
    });
    all.push(Case {
        name: "string_fields",
        description: "four UTF-8 string fields",
        schema: schema(
            "bench_string",
            (0..4)
                .map(|i| field(&format!("s{i}"), "string", false))
                .collect(),
        ),
        columns: (0..4).map(|i| (format!("s{i}"), format!("s{i}"))).collect(),
        row: Box::new(|index| {
            let values: Vec<String> = (0..4)
                .map(|column| format!("value-{column}-{index:08}"))
                .collect();
            format!("{},{}", timestamp(index), values.join(","))
        }),
    });
    all.push(Case {
        name: "wide_schema",
        description: "twelve mixed payload fields",
        schema: schema(
            "bench_wide",
            vec![
                decimal("d0", false),
                decimal("d1", true),
                decimal("d2", true),
                field("i0", "int64", false),
                field("i1", "int64", true),
                field("u0", "uint32", false),
                field("f0", "float64", false),
                field("f1", "float64", true),
                field("s0", "string", false),
                field("s1", "string", true),
                field("b0", "bool", false),
                field("t0", "timestamp_ns", true),
            ],
        ),
        columns: vec![
            ("d0".into(), "d0".into()),
            ("d1".into(), "d1".into()),
            ("d2".into(), "d2".into()),
            ("i0".into(), "i0".into()),
            ("i1".into(), "i1".into()),
            ("u0".into(), "u0".into()),
            ("f0".into(), "f0".into()),
            ("f1".into(), "f1".into()),
            ("s0".into(), "s0".into()),
            ("s1".into(), "s1".into()),
            ("b0".into(), "b0".into()),
            ("t0".into(), "t0".into()),
        ],
        row: Box::new(|index| {
            format!(
                "{},0.{:018},0.{:018},0.{:018},{},{},{},{}.5,{}.25,tag-{},optional-{},{},{}",
                timestamp(index),
                index % 1000,
                index % 997,
                index % 991,
                -(index as i64),
                index % 500,
                index % 100_000,
                index % 10_000,
                index % 1000,
                index % 7,
                index % 5,
                if index % 2 == 0 { "true" } else { "false" },
                timestamp(index + 1),
            )
        }),
    });
    all.push(Case {
        name: "multi_source_mapping",
        description: "eight mapped fields with provider-specific column names",
        schema: schema(
            "bench_multi_source",
            vec![
                decimal("rate_a", true),
                decimal("rate_b", true),
                decimal("price_a", true),
                decimal("price_b", true),
                field("count_a", "int64", true),
                field("count_b", "int64", true),
                field("label_a", "string", true),
                field("label_b", "string", true),
            ],
        ),
        columns: vec![
            ("rate_a".into(), "provider_rate_alpha".into()),
            ("rate_b".into(), "vendor_rate_beta".into()),
            ("price_a".into(), "source_price_alpha".into()),
            ("price_b".into(), "source_price_beta".into()),
            ("count_a".into(), "alpha_counter".into()),
            ("count_b".into(), "beta_counter".into()),
            ("label_a".into(), "alpha_label".into()),
            ("label_b".into(), "beta_label".into()),
        ],
        row: Box::new(|index| {
            format!(
                "{},0.{:018},0.{:018},0.{:018},0.{:018},{},{},alpha-{},beta-{}",
                timestamp(index),
                index % 1000,
                index % 997,
                index % 991,
                index % 983,
                index % 100_000,
                index % 50_000,
                index % 31,
                index % 29,
            )
        }),
    });
    all
}

fn timestamp(index: u64) -> i64 {
    1_700_000_000_000 + index as i64
}

fn write_custom_csv(path: &Path, case: &Case, records: u64) {
    let mut body = String::with_capacity(records as usize * 64);
    body.push_str("event_time");
    for (_, source) in &case.columns {
        body.push(',');
        body.push_str(source);
    }
    body.push('\n');
    for index in 0..records {
        body.push_str(&(case.row)(index));
        body.push('\n');
    }
    fs::write(path, body).expect("write benchmark CSV");
}

fn custom_job(
    root: &Path,
    case: &Case,
    source: &Path,
    dataset: &Path,
    staging: &Path,
) -> CustomJob {
    let mut mapping = BTreeMap::new();
    mapping.insert("event_timestamp_ns".to_owned(), mapping_entry("event_time"));
    for (canonical, source_name) in &case.columns {
        let mut entry = mapping_entry(source_name);
        if canonical == "t0" || canonical == "next_funding_timestamp_ns" {
            entry.encoding = Some(TimestampEncoding::Milliseconds);
        }
        mapping.insert(canonical.clone(), entry);
    }
    let document = serde_json::to_value(case.schema.document()).expect("schema document");
    let mut job = CustomJob {
        protocol_version: 1,
        kind: "canonical_custom_job".to_owned(),
        job_id: 1,
        dataset_id: 1,
        instrument_namespace: Some("benchmark".to_owned()),
        canonical_schema: SchemaPin {
            id: case.schema.id.clone(),
            version: 1,
            fingerprint: case.schema.fingerprint(),
            document,
        },
        profile: ProfilePin {
            id: format!("benchmark.perpetual.linear.{}", case.schema.id),
            fingerprint: String::new(),
        },
        stream: StreamContext {
            exchange: "bybit".to_owned(),
            instrument_id: 1,
            symbol: "BTCUSDT".to_owned(),
            stream_id: format!("benchmark.{}", case.schema.id),
        },
        source: SourceSpec {
            path: source.to_path_buf(),
            format: SourceFormat::Csv,
            container: finthesis_engine::shared::io::container::SourceContainer::Plain,
            member: None,
            header: Some(true),
            delimiter: None,
            ordering: SourceOrdering::SourceOrdered,
            input_sha256: None,
            input_size_bytes: None,
        },
        timestamp_encoding: TimestampEncoding::Milliseconds,
        null_values: vec![String::new()],
        trim: true,
        mapping,
        output: CustomOutput {
            staging_path: staging.to_path_buf(),
            dataset_path: dataset.to_path_buf(),
        },
        resources: resources(root),
        integrity_policy: strict_policy(),
    };
    job.profile.fingerprint = CompiledPlan::compile_unpinned(&job)
        .expect("compilable benchmark job")
        .profile_fingerprint();
    job
}

fn run_custom_case(name: &str, records: u64, iterations: u32) -> serde_json::Value {
    let case = cases()
        .into_iter()
        .find(|case| case.name == name)
        .expect("known case");
    let directory = Temporary::new(name);
    let source = directory.0.join("source.csv");
    write_custom_csv(&source, &case, records);
    let input_bytes = fs::metadata(&source).map(|meta| meta.len()).unwrap_or(0);

    // Schema compilation cost (plan compile, fingerprint verification, header mapping).
    let compile_start = Instant::now();
    for _ in 0..50 {
        let job = custom_job(
            &directory.0,
            &case,
            &source,
            &directory.0.join("compile-dataset"),
            &directory.0.join("compile-staging"),
        );
        CompiledPlan::compile(&job).expect("compile plan");
    }
    let schema_compile_ms = compile_start.elapsed().as_secs_f64() * 1000.0 / 50.0;

    let mut durations = Vec::new();
    let mut output_bytes = 0;
    let mut files_written = 0;
    let mut verify_ms = 0.0;
    for iteration in 0..iterations {
        let dataset = directory.0.join(format!("dataset-{iteration}"));
        let staging = directory.0.join(format!("staging-{iteration}"));
        let job = custom_job(&directory.0, &case, &source, &dataset, &staging);
        let start = Instant::now();
        let evidence = execute_custom_job(&job).expect("custom benchmark publication");
        let elapsed = start.elapsed().as_secs_f64();
        durations.push(elapsed);
        output_bytes = evidence["files"]
            .as_array()
            .and_then(|files| {
                files
                    .iter()
                    .map(|file| file["size_bytes"].as_u64().unwrap_or(0))
                    .sum::<u64>()
                    .into()
            })
            .unwrap_or(0);
        files_written = evidence["files_written"].as_u64().unwrap_or(0);
        if iteration == 0 {
            let verify_start = Instant::now();
            verify_custom_publication(&dataset).expect("verify publication");
            verify_ms = verify_start.elapsed().as_secs_f64() * 1000.0;
        }
    }
    let median = {
        let mut sorted = durations.clone();
        sorted.sort_by(|left, right| left.partial_cmp(right).unwrap());
        sorted[sorted.len() / 2]
    };
    json!({
        "case": case.name,
        "description": case.description,
        "path": "custom",
        "records": records,
        "iterations": iterations,
        "median_seconds": median,
        "records_per_second": records as f64 / median,
        "input_bytes": input_bytes,
        "output_bytes": output_bytes,
        "input_mb_per_second": (input_bytes as f64 / (1024.0 * 1024.0)) / median,
        "output_mb_per_second": (output_bytes as f64 / (1024.0 * 1024.0)) / median,
        "files_written": files_written,
        "schema_compile_ms": schema_compile_ms,
        "verification_ms": verify_ms,
        "peak_rss_bytes": peak_rss_bytes(),
    })
}

fn run_baseline_case(records: u64, iterations: u32) -> serde_json::Value {
    let directory = Temporary::new("baseline-trade");
    let source = directory.0.join("trades.csv");
    let mut body = String::with_capacity(records as usize * 48);
    body.push_str("timestamp,price,size,side\n");
    for index in 0..records {
        body.push_str(&format!(
            "{},{}.5,0.{:08},{}\n",
            timestamp(index),
            60_000 + (index % 1000),
            index % 100_000_000,
            if index % 2 == 0 { "buy" } else { "sell" }
        ));
    }
    fs::write(&source, &body).expect("write baseline CSV");
    let input_bytes = fs::metadata(&source).map(|meta| meta.len()).unwrap_or(0);

    let mut durations = Vec::new();
    let mut output_bytes = 0;
    let mut files_written = 0;
    for iteration in 0..iterations {
        let output = directory.0.join(format!("trades-{iteration}"));
        let start = Instant::now();
        let mut writer: ParquetTradeWriter =
            ParquetTradeWriter::new(&output, resources(&directory.0).parquet)
                .expect("trade writer");
        let mut reader = csv::ReaderBuilder::new()
            .has_headers(true)
            .from_path(&source)
            .expect("read baseline CSV");
        for record in reader.byte_records() {
            let record = record.expect("baseline record");
            let timestamp_ns = std::str::from_utf8(&record[0])
                .ok()
                .and_then(|value| value.parse::<i64>().ok())
                .expect("timestamp")
                * 1_000_000;
            let price = parse_decimal(&record[1], "price").expect("price");
            let quantity = parse_decimal(&record[2], "quantity").expect("quantity");
            let side = if record[3] == *b"buy" {
                TradeSide::Buy
            } else {
                TradeSide::Sell
            };
            writer
                .write_trade(Trade {
                    envelope: EventEnvelope {
                        event_timestamp_ns: timestamp_ns,
                        system_timestamp_ns: None,
                        exchange: Exchange::Bybit,
                        instrument_id: 1,
                        symbol: "BTCUSDT".to_owned(),
                        stream_id: "bybit.perpetual.linear.BTCUSDT.trades".to_owned(),
                    },
                    trade_id: None,
                    sequence: None,
                    side,
                    price,
                    quantity_base: Some(quantity),
                    quantity_quote: None,
                    quantity_contracts: None,
                    is_rpi: None,
                    trade_iv: None,
                    mark_iv: None,
                    index_price: None,
                    mark_price: None,
                })
                .expect("write trade");
        }
        writer.finish().expect("finish trade writer");
        durations.push(start.elapsed().as_secs_f64());
        output_bytes = fs::read_dir(&output)
            .expect("trade output")
            .filter_map(|entry| entry.ok())
            .filter_map(|entry| entry.metadata().ok())
            .map(|meta| meta.len())
            .sum();
        files_written = writer.metrics().files_written;
    }
    let median = {
        let mut sorted = durations.clone();
        sorted.sort_by(|left, right| left.partial_cmp(right).unwrap());
        sorted[sorted.len() / 2]
    };
    json!({
        "case": "baseline_trade",
        "description": "built-in specialized trade path (CSV parse + Trade + ParquetTradeWriter)",
        "path": "builtin_trade",
        "records": records,
        "iterations": iterations,
        "median_seconds": median,
        "records_per_second": records as f64 / median,
        "input_bytes": input_bytes,
        "output_bytes": output_bytes,
        "input_mb_per_second": (input_bytes as f64 / (1024.0 * 1024.0)) / median,
        "output_mb_per_second": (output_bytes as f64 / (1024.0 * 1024.0)) / median,
        "files_written": files_written,
        "trade_schema_columns": trade_schema().fields().len(),
        "peak_rss_bytes": peak_rss_bytes(),
    })
}

fn type_sizes() -> serde_json::Value {
    use finthesis_engine::shared::domain::canonical::{CanonicalEvent, L2LevelUpdate};
    json!({
        "CanonicalEvent": std::mem::size_of::<CanonicalEvent>(),
        "Trade": std::mem::size_of::<Trade>(),
        "L2LevelUpdate": std::mem::size_of::<L2LevelUpdate>(),
        "EventEnvelope": std::mem::size_of::<EventEnvelope>(),
    })
}

// -----------------------------------------------------------------------------
// Stage benchmarks
// -----------------------------------------------------------------------------

fn stage_report(
    case: &str,
    description: &str,
    records: u64,
    iterations: u32,
    mut run: impl FnMut() -> f64,
) -> serde_json::Value {
    let mut durations = Vec::with_capacity(iterations as usize);
    for _ in 0..iterations {
        durations.push(run());
    }
    durations.sort_by(|left, right| left.partial_cmp(right).unwrap());
    let median = durations[durations.len() / 2];
    json!({
        "case": case,
        "description": description,
        "path": "stage",
        "records": records,
        "iterations": iterations,
        "median_seconds": median,
        "records_per_second": if median > 0.0 { records as f64 / median } else { 0.0 },
        "peak_rss_bytes": peak_rss_bytes(),
    })
}

fn run_schema_parse_case(records: u64, iterations: u32) -> serde_json::Value {
    let text = r#"schema_version = 1

[schema]
id = "bench_schema"
version = 1
description = "Benchmark schema"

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

[[fields]]
name = "wide"
type = "decimal"
precision = 60
scale = 20
nullable = true

[[fields]]
name = "label"
type = "string"
nullable = true

[[fields]]
name = "when"
type = "timestamp_ns"
nullable = true
"#;
    let per_iteration = 1000u64;
    let mut report = stage_report(
        "schema_parse",
        "TOML parse, validation and fingerprint",
        0,
        iterations,
        || {
            let start = Instant::now();
            for _ in 0..per_iteration {
                let schema = CanonicalSchema::parse_toml(text).expect("benchmark schema");
                std::hint::black_box(schema.fingerprint());
            }
            start.elapsed().as_secs_f64()
        },
    );
    let median = report["median_seconds"].as_f64().unwrap_or(1.0);
    report["operations"] = json!(per_iteration * iterations as u64);
    report["operations_per_second"] = json!(per_iteration as f64 / median);
    let _ = records;
    report
}

fn decode_plan(records: u64, format: SourceFormat) -> (CompiledPlan, PathBuf, Temporary) {
    let case = cases()
        .into_iter()
        .find(|case| case.name == "decimal_heavy")
        .expect("case");
    let directory = Temporary::new("decode");
    let source = directory.0.join(if format == SourceFormat::Csv {
        "source.csv"
    } else {
        "source.jsonl"
    });
    if format == SourceFormat::Csv {
        write_custom_csv(&source, &case, records);
    } else {
        let mut body = String::new();
        for index in 0..records {
            body.push_str(&format!(
                "{{\"event_time\":{},\"d0\":\"0.{:018}\",\"d1\":\"0.{:018}\",\"d2\":\"0.{:018}\",\"d3\":\"0.{:018}\",\"d4\":\"0.{:018}\"}}\n",
                timestamp(index),
                index % 1000,
                index % 997,
                index % 991,
                index % 983,
                index % 977
            ));
        }
        fs::write(&source, body).expect("write benchmark JSONL");
    }
    let mut job = custom_job(
        &directory.0,
        &case,
        &source,
        &directory.0.join("dataset"),
        &directory.0.join("staging"),
    );
    job.source.format = format;
    if format == SourceFormat::Jsonl {
        job.source.header = None;
    }
    job.profile.fingerprint = CompiledPlan::compile_unpinned(&job)
        .expect("compilable decode job")
        .profile_fingerprint();
    let plan = CompiledPlan::compile(&job).expect("compile decode plan");
    (plan, source, directory)
}

fn run_decode_case(name: &str, records: u64, iterations: u32) -> serde_json::Value {
    let format = if name == "decode_jsonl" {
        SourceFormat::Jsonl
    } else {
        SourceFormat::Csv
    };
    let (mut plan, source, _directory) = decode_plan(records, format);
    if format == SourceFormat::Csv {
        let mut header_reader = csv::ReaderBuilder::new()
            .has_headers(true)
            .from_path(&source)
            .expect("benchmark CSV");
        let headers: Vec<String> = header_reader
            .byte_headers()
            .expect("benchmark header")
            .iter()
            .map(|field| String::from_utf8(field.to_vec()).expect("utf8 header"))
            .collect();
        plan.resolve_header(&headers)
            .expect("resolve benchmark header");
    }
    let mut row_buffer: Vec<Option<finthesis_engine::shared::canonical_schema::Scalar>> =
        vec![None; plan.columns.len()];
    let label = if format == SourceFormat::Csv {
        "CSV decode, decimal parsing and constraint checks (no Arrow/Parquet)"
    } else {
        "JSONL decode, decimal parsing and constraint checks (no Arrow/Parquet)"
    };
    stage_report(name, label, records, iterations, || {
        let start = Instant::now();
        let mut accepted = 0u64;
        with_validated_source_reader(
            &source,
            plan.container(),
            plan.source.member.as_deref(),
            |reader| {
                match format {
                    SourceFormat::Csv => {
                        let mut csv_reader = csv::ReaderBuilder::new()
                            .has_headers(true)
                            .from_reader(reader);
                        for record in csv_reader.byte_records() {
                            let record = record.expect("csv record");
                            row_buffer.fill(None);
                            let timestamp_raw = match &plan.event_timestamp.extract {
                                Extract::Source(SourceKey::Position(position)) => record
                                    .get(*position)
                                    .map(RawField::Bytes)
                                    .unwrap_or(RawField::Missing),
                                _ => RawField::Missing,
                            };
                            let timestamp = decode_timestamp(
                                &plan.event_timestamp,
                                timestamp_raw,
                                plan.trim,
                                "event_timestamp_ns",
                            )
                            .expect("timestamp")
                            .expect("value");
                            for (index, column) in plan.columns.iter().enumerate() {
                                if let Extract::Source(SourceKey::Position(position)) =
                                    &column.extract
                                {
                                    let raw = record
                                        .get(*position)
                                        .map(RawField::Bytes)
                                        .unwrap_or(RawField::Missing);
                                    row_buffer[index] =
                                        decode_payload(column, raw, plan.trim).expect("decode");
                                }
                            }
                            std::hint::black_box((timestamp, &row_buffer));
                            accepted += 1;
                        }
                    }
                    SourceFormat::Jsonl => {
                        let mut decoder = JsonlDecoder::new(reader);
                        while let Some(value) = decoder.next_json().expect("jsonl") {
                            row_buffer.fill(None);
                            let timestamp_raw = match &plan.event_timestamp.extract {
                                Extract::Source(SourceKey::Name(name)) => RawField::Json(
                                    value.get(name).unwrap_or(&serde_json::Value::Null),
                                ),
                                _ => RawField::Missing,
                            };
                            let timestamp = decode_timestamp(
                                &plan.event_timestamp,
                                timestamp_raw,
                                plan.trim,
                                "event_timestamp_ns",
                            )
                            .expect("timestamp")
                            .expect("value");
                            for (index, column) in plan.columns.iter().enumerate() {
                                if let Extract::Source(SourceKey::Name(name)) = &column.extract {
                                    let raw = RawField::Json(
                                        value.get(name).unwrap_or(&serde_json::Value::Null),
                                    );
                                    row_buffer[index] =
                                        decode_payload(column, raw, plan.trim).expect("decode");
                                }
                            }
                            std::hint::black_box((timestamp, &row_buffer));
                            accepted += 1;
                        }
                    }
                }
                Ok(accepted)
            },
        )
        .expect("decode run");
        start.elapsed().as_secs_f64()
    })
}

fn run_integrity_case(records: u64, iterations: u32) -> serde_json::Value {
    let policy = strict_policy();
    stage_report(
        "integrity_evaluation",
        "per-record observation recording and policy evaluation",
        records,
        iterations,
        || {
            let start = Instant::now();
            let mut recorder = IntegrityRecorder::new("benchmark", "benchmark");
            let mut trace = IntegrityObservationTrace::default();
            trace.passed(finthesis_engine::shared::validation::IntegrityCategory::ParseFailure);
            trace.passed(finthesis_engine::shared::validation::IntegrityCategory::InvalidRecord);
            trace.passed(
                finthesis_engine::shared::validation::IntegrityCategory::TransformationFailure,
            );
            let mut last = None;
            for index in 0..records {
                let timestamp = timestamp(index);
                if let Some(previous) = last {
                    recorder
                        .ordering(timestamp < previous, timestamp)
                        .expect("ordering");
                }
                trace.event_timestamp_ns = Some(timestamp);
                recorder
                    .observe(&trace, None, Some(timestamp))
                    .expect("observe");
                last = Some(timestamp);
            }
            let outcome = recorder.evaluate(&policy).expect("evaluate");
            std::hint::black_box(outcome.status);
            start.elapsed().as_secs_f64()
        },
    )
}

fn run_merge_case(records: u64, iterations: u32) -> serde_json::Value {
    let directory = Temporary::new("merge");
    let case = cases()
        .into_iter()
        .find(|case| case.name == "decimal_heavy")
        .expect("case");
    let half = records / 2;
    let mut datasets = Vec::new();
    for part in 0..2u64 {
        let source = directory.0.join(format!("input-{part}.csv"));
        let mut body = String::from("event_time,d0,d1,d2,d3,d4\n");
        for index in 0..half {
            body.push_str(&format!(
                "{},0.{:018},0.{:018},0.{:018},0.{:018},0.{:018}\n",
                timestamp(index * 2 + part),
                index % 1000,
                index % 997,
                index % 991,
                index % 983,
                index % 977
            ));
        }
        fs::write(&source, body).expect("write merge input");
        let dataset = directory.0.join(format!("dataset-{part}"));
        let job = custom_job(
            &directory.0,
            &case,
            &source,
            &dataset,
            &directory.0.join(format!("staging-{part}")),
        );
        let evidence = execute_custom_job(&job).expect("normalize merge input");
        datasets.push((
            dataset.to_string_lossy().into_owned(),
            evidence["manifest_sha256"]
                .as_str()
                .expect("manifest digest")
                .to_owned(),
        ));
    }
    let mut durations = Vec::new();
    for iteration in 0..iterations {
        let job: CanonicalMergeJob = serde_json::from_value(json!({
            "protocol_version": 1,
            "kind": "canonical_custom_merge",
            "job_id": 1,
            "dataset_id": 1,
            "canonical_schema": {
                "id": case.schema.id,
                "version": 1,
                "fingerprint": case.schema.fingerprint(),
                "document": serde_json::to_value(case.schema.document()).expect("document"),
            },
            "inputs": datasets.iter().map(|(path, digest)| json!({"path": path, "manifest_sha256": digest})).collect::<Vec<_>>(),
            "output": {
                "staging_path": directory.0.join(format!("merge-staging-{iteration}")),
                "dataset_path": directory.0.join(format!("merge-dataset-{iteration}")),
            },
            "resources": resources(&directory.0),
        }))
        .expect("merge job");
        let start = Instant::now();
        let evidence = execute_canonical_merge(&job).expect("merge");
        durations.push(start.elapsed().as_secs_f64());
        std::hint::black_box(evidence);
    }
    durations.sort_by(|left, right| left.partial_cmp(right).unwrap());
    let median = durations[durations.len() / 2];
    let merged = (half * 2) as u64;
    json!({
        "case": "merge_homogeneous",
        "description": "homogeneous chronological merge of two normalized datasets (input verification + write + output verification)",
        "path": "merge",
        "records": merged,
        "iterations": iterations,
        "median_seconds": median,
        "records_per_second": merged as f64 / median,
        "peak_rss_bytes": peak_rss_bytes(),
    })
}

fn main() {
    let arguments: Vec<String> = std::env::args().skip(1).collect();
    let case_arguments: Vec<&str> = arguments.iter().map(String::as_str).collect();
    if let Some(index) = case_arguments.iter().position(|arg| *arg == "--case") {
        let name = case_arguments.get(index + 1).copied().unwrap_or("narrow");
        let records = parse_u64(&case_arguments, "--records", 100_000);
        let iterations = parse_u64(&case_arguments, "--iterations", 3) as u32;
        let value = match name {
            "baseline_trade" => run_baseline_case(records, iterations),
            "decode_csv" | "decode_jsonl" => run_decode_case(name, records, iterations),
            "integrity_evaluation" => run_integrity_case(records, iterations),
            "merge_homogeneous" => run_merge_case(records, iterations),
            "schema_parse" => run_schema_parse_case(records, iterations),
            _ => run_custom_case(name, records, iterations),
        };
        println!("{value}");
        return;
    }
    let records = parse_u64(&case_arguments, "--records", 100_000);
    let iterations = parse_u64(&case_arguments, "--iterations", 3);
    let names = [
        "narrow",
        "decimal_heavy",
        "numeric_heavy",
        "nullable_fields",
        "string_fields",
        "wide_schema",
        "multi_source_mapping",
        "baseline_trade",
        "decode_csv",
        "decode_jsonl",
        "integrity_evaluation",
        "merge_homogeneous",
        "schema_parse",
    ];
    let executable = std::env::current_exe().expect("current executable");
    let mut results = Vec::new();
    for name in names {
        let output = Command::new(&executable)
            .args([
                "--case",
                name,
                "--records",
                &records.to_string(),
                "--iterations",
                &iterations.to_string(),
            ])
            .output()
            .expect("run benchmark case");
        if !output.status.success() {
            eprintln!(
                "benchmark case {name} failed: {}",
                String::from_utf8_lossy(&output.stderr)
            );
            std::process::exit(1);
        }
        let value: serde_json::Value =
            serde_json::from_slice(&output.stdout).expect("benchmark case JSON");
        results.push(value);
    }
    let report = json!({
        "schema_version": 1,
        "kind": "canonical_custom_benchmark",
        "engine": "finthesis-engine",
        "type_sizes_bytes": type_sizes(),
        "cases": results,
    });
    println!(
        "{}",
        serde_json::to_string_pretty(&report).expect("report JSON")
    );
}

fn parse_u64(arguments: &[&str], name: &str, default: u64) -> u64 {
    arguments
        .iter()
        .position(|arg| *arg == name)
        .and_then(|index| arguments.get(index + 1))
        .and_then(|value| value.parse().ok())
        .unwrap_or(default)
}
