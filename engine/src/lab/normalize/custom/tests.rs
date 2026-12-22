use std::collections::BTreeMap;
use std::fs;
use std::path::Path;

use arrow_array::{Array, Decimal128Array, Int64Array, StringArray, TimestampNanosecondArray};
use arrow_schema::{DataType, TimeUnit};
use tempfile::TempDir;

use super::config::{
    CustomJob, CustomOutput, MappingConversion, MappingEntry, ProfilePin, SchemaPin, SourceFormat,
    SourceSpec, StreamContext,
};
use super::plan::CompiledPlan;
use super::run::execute_custom_job;
use super::verify::verify_custom_publication;
use crate::shared::{
    canonical_schema::CanonicalSchema,
    historical::{IntegrityPolicy, ResourceConfig, limits::NormalizationLimits},
    normalization::TimestampEncoding,
    persistence::config::ParquetResourceConfig,
};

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

[[fields]]
name = "next_funding_timestamp_ns"
type = "timestamp_ns"
nullable = true
unit = "nanoseconds"
"#;

fn schema(text: &str) -> CanonicalSchema {
    CanonicalSchema::parse_toml(text).expect("valid schema")
}

fn policy(action: &str, max_count: Option<u64>) -> IntegrityPolicy {
    let rule = serde_json::json!({
        "action": action,
        "max_count": max_count,
        "max_rate": null,
        "minimum_samples": 0,
        "windows": {},
    });
    serde_json::from_value(serde_json::json!({
        "enabled": true,
        "parse_failure": rule,
        "invalid_record": rule,
        "sequence_gap": rule,
        "timestamp_regression": rule,
        "missing_snapshot": rule,
        "invalid_book": rule,
        "transformation_failure": rule,
    }))
    .expect("valid integrity policy")
}

fn resources(root: &Path, row_group: u64, file: u64) -> ResourceConfig {
    ResourceConfig {
        normalization_limits: NormalizationLimits::default(),
        workers: 1,
        memory_budget_bytes: 1 << 30,
        scratch_path: root.join("scratch"),
        scratch_budget_bytes: 1 << 30,
        parquet: ParquetResourceConfig {
            row_group_target_bytes: row_group,
            file_target_bytes: file,
        },
    }
}

fn job(
    root: &Path,
    schema: &CanonicalSchema,
    profile_id: &str,
    source: SourceSpec,
    mapping: BTreeMap<String, MappingEntry>,
) -> CustomJob {
    let mut document = CustomJob {
        protocol_version: 1,
        kind: "canonical_custom_job".to_owned(),
        job_id: 7,
        dataset_id: 11,
        instrument_namespace: Some("local".to_owned()),
        canonical_schema: SchemaPin {
            id: schema.id.clone(),
            version: schema.version,
            fingerprint: schema.fingerprint(),
            document: serde_json::to_value(schema.document()).unwrap(),
        },
        profile: ProfilePin {
            id: profile_id.to_owned(),
            fingerprint: String::new(),
        },
        stream: StreamContext {
            exchange: "bybit".to_owned(),
            instrument_id: 1,
            symbol: "BTCUSDT".to_owned(),
            stream_id: format!("bybit.perpetual.linear.BTCUSDT.{profile_id}"),
        },
        source,
        timestamp_encoding: TimestampEncoding::Milliseconds,
        null_values: vec![String::new(), "NULL".to_owned()],
        trim: true,
        mapping,
        output: CustomOutput {
            staging_path: root.join("out/.staging"),
            dataset_path: root.join("out/dataset"),
        },
        resources: resources(root, 1 << 20, 1 << 24),
        integrity_policy: policy("fail", Some(0)),
    };
    let fingerprint = CompiledPlan::compile_unpinned(&document)
        .expect("compilable plan")
        .profile_fingerprint();
    document.profile.fingerprint = fingerprint;
    document
}

fn csv_source(root: &Path, body: &str) -> SourceSpec {
    let path = root.join("source.csv");
    fs::write(&path, body).unwrap();
    SourceSpec {
        path,
        format: SourceFormat::Csv,
        container: crate::shared::io::container::SourceContainer::Plain,
        member: None,
        header: Some(true),
        delimiter: None,
        ordering: Default::default(),
        input_sha256: None,
        input_size_bytes: None,
    }
}

fn jsonl_source(root: &Path, body: &str) -> SourceSpec {
    let path = root.join("source.jsonl");
    fs::write(&path, body).unwrap();
    SourceSpec {
        path,
        format: SourceFormat::Jsonl,
        container: crate::shared::io::container::SourceContainer::Plain,
        member: None,
        header: None,
        delimiter: None,
        ordering: Default::default(),
        input_sha256: None,
        input_size_bytes: None,
    }
}

fn entry(source: &str) -> MappingEntry {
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

fn funding_mapping() -> BTreeMap<String, MappingEntry> {
    let mut mapping = BTreeMap::new();
    mapping.insert("event_timestamp_ns".to_owned(), entry("fundingTime"));
    mapping.insert("funding_rate".to_owned(), entry("fundingRate"));
    mapping.insert("mark_price".to_owned(), entry("markPrice"));
    let mut next = entry("nextFundingTime");
    next.encoding = Some(TimestampEncoding::Milliseconds);
    mapping.insert("next_funding_timestamp_ns".to_owned(), next);
    mapping
}

fn read_batches(root: &Path) -> Vec<arrow_array::RecordBatch> {
    use parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder;
    let path = root.join("data/part-000000.parquet");
    let file = fs::File::open(path).unwrap();
    let builder = ParquetRecordBatchReaderBuilder::try_new(file).unwrap();
    builder
        .build()
        .unwrap()
        .collect::<Result<Vec<_>, _>>()
        .unwrap()
}

#[test]
fn csv_profile_publishes_typed_columns_and_evidence() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let source = csv_source(
        dir.path(),
        "fundingTime,fundingRate,markPrice,nextFundingTime\n\
         1700000000000,0.0001,65000.50,1700028800000\n\
         1700003600000,-0.000237500000000000,,1700032400000\n",
    );
    let job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        source,
        funding_mapping(),
    );
    let evidence = execute_custom_job(&job).expect("publication");

    assert_eq!(evidence["verified"], true);
    assert_eq!(evidence["events_written"], 2);
    assert_eq!(evidence["files_written"], 1);
    assert_eq!(
        evidence["canonical_schema"]["fingerprint"],
        schema.fingerprint()
    );
    assert_eq!(
        evidence["normalization_profile"]["id"],
        "bybit.perpetual.linear.funding_rate"
    );
    assert_eq!(evidence["integrity_status"], "ok");
    assert_eq!(evidence["stream"]["exchange"], "bybit");
    assert_eq!(evidence["stream"]["instrument_id"], 1);

    let batches = read_batches(&dir.path().join("out/dataset"));
    assert_eq!(batches.len(), 1);
    let batch = &batches[0];
    assert_eq!(batch.num_rows(), 2);
    let schema_ref = batch.schema();
    let names: Vec<&str> = schema_ref
        .fields()
        .iter()
        .map(|f| f.name().as_str())
        .collect();
    assert_eq!(
        names,
        vec![
            "event_timestamp_ns",
            "system_timestamp_ns",
            "exchange",
            "instrument_id",
            "symbol",
            "stream_id",
            "funding_rate",
            "mark_price",
            "next_funding_timestamp_ns",
        ]
    );
    assert_eq!(
        schema_ref
            .field_with_name("funding_rate")
            .unwrap()
            .data_type(),
        &DataType::Decimal128(38, 18)
    );
    assert_eq!(
        schema_ref
            .field_with_name("next_funding_timestamp_ns")
            .unwrap()
            .data_type(),
        &DataType::Timestamp(TimeUnit::Nanosecond, None)
    );
    assert!(
        schema_ref
            .field_with_name("next_funding_timestamp_ns")
            .unwrap()
            .is_nullable()
    );

    let rate = batch
        .column_by_name("funding_rate")
        .unwrap()
        .as_any()
        .downcast_ref::<Decimal128Array>()
        .unwrap();
    // 38 digit coefficient: 0.0001 at scale 18 is 10^14 and -0.0002375 is -237500000000000.
    assert_eq!(rate.value(0), 100_000_000_000_000);
    assert_eq!(rate.value(1), -237_500_000_000_000);
    assert_eq!(rate.precision(), 38);
    assert_eq!(rate.scale(), 18);

    let mark = batch
        .column_by_name("mark_price")
        .unwrap()
        .as_any()
        .downcast_ref::<Decimal128Array>()
        .unwrap();
    assert!(!mark.is_null(0));
    assert_eq!(mark.value(0), 65_000_500_000_000_000_000_000);
    assert!(mark.is_null(1));

    let next = batch
        .column_by_name("next_funding_timestamp_ns")
        .unwrap()
        .as_any()
        .downcast_ref::<TimestampNanosecondArray>()
        .unwrap();
    assert_eq!(next.value(0), 1_700_028_800_000_000_000);

    let timestamps = batch
        .column_by_name("event_timestamp_ns")
        .unwrap()
        .as_any()
        .downcast_ref::<Int64Array>()
        .unwrap();
    assert_eq!(timestamps.value(0), 1_700_000_000_000_000_000);
    let exchange = batch
        .column_by_name("exchange")
        .unwrap()
        .as_any()
        .downcast_ref::<StringArray>()
        .unwrap();
    assert_eq!(exchange.value(0), "bybit");

    // Re-verification from disk reproduces the same authoritative evidence.
    let verified = verify_custom_publication(&dir.path().join("out/dataset")).unwrap();
    assert_eq!(verified["manifest_sha256"], evidence["manifest_sha256"]);
    assert_eq!(verified["files"], evidence["files"]);
    assert_eq!(verified["canonical_schema"], evidence["canonical_schema"]);
}

#[test]
fn jsonl_profile_supports_enums_constants_and_exact_multipliers() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(
        r#"
schema_version = 1
[schema]
id = "liquidation"
version = 1
[[fields]]
name = "side"
type = "enum"
values = ["buy", "sell"]
[[fields]]
name = "execution_price"
type = "decimal"
precision = 30
scale = 8
[[fields]]
name = "quantity"
type = "decimal"
precision = 30
scale = 8
[[fields]]
name = "liquidation_identifier"
type = "string"
nullable = true
[[fields]]
name = "venue_kind"
type = "string"
"#,
    );
    let source = jsonl_source(
        dir.path(),
        concat!(
            "{\"ts\":1700000000000,\"side\":\"Buy\",\"price\":\"65000.12345678\",\"qty\":\"2.5\",\"id\":\"L-1\"}\n",
            "{\"ts\":1700000001000,\"side\":\"sell\",\"price\":\"64999.5\",\"qty\":\"10\",\"id\":null}\n",
        ),
    );
    let mut mapping = BTreeMap::new();
    mapping.insert("event_timestamp_ns".to_owned(), entry("ts"));
    let mut side = entry("side");
    side.conversion = Some(MappingConversion::Map);
    let mut values = BTreeMap::new();
    values.insert("Buy".to_owned(), "buy".to_owned());
    values.insert("sell".to_owned(), "sell".to_owned());
    side.values = Some(values);
    mapping.insert("side".to_owned(), side);
    mapping.insert("execution_price".to_owned(), entry("price"));
    let mut quantity = entry("qty");
    quantity.multiplier = Some("10".to_owned());
    mapping.insert("quantity".to_owned(), quantity);
    mapping.insert("liquidation_identifier".to_owned(), entry("id"));
    let mut venue = entry("");
    venue.source = None;
    venue.constant = Some(serde_json::json!("perpetual"));
    mapping.insert("venue_kind".to_owned(), venue);

    let job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.liquidation",
        source,
        mapping,
    );
    let evidence = execute_custom_job(&job).expect("publication");
    assert_eq!(evidence["events_written"], 2);

    let batches = read_batches(&dir.path().join("out/dataset"));
    let batch = &batches[0];
    let side = batch
        .column_by_name("side")
        .unwrap()
        .as_any()
        .downcast_ref::<StringArray>()
        .unwrap();
    assert_eq!(side.value(0), "buy");
    assert_eq!(side.value(1), "sell");
    let quantity = batch
        .column_by_name("quantity")
        .unwrap()
        .as_any()
        .downcast_ref::<Decimal128Array>()
        .unwrap();
    // 2.5 * 10 = 25 at scale 8
    assert_eq!(quantity.value(0), 2_500_000_000);
    assert_eq!(quantity.value(1), 10_000_000_000);
    let identifier = batch
        .column_by_name("liquidation_identifier")
        .unwrap()
        .as_any()
        .downcast_ref::<StringArray>()
        .unwrap();
    assert_eq!(identifier.value(0), "L-1");
    assert!(identifier.is_null(1));
    let venue = batch
        .column_by_name("venue_kind")
        .unwrap()
        .as_any()
        .downcast_ref::<StringArray>()
        .unwrap();
    assert_eq!(venue.value(1), "perpetual");
}

#[test]
fn positional_csv_mapping_does_not_require_headers() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(
        r#"
schema_version = 1
[schema]
id = "open_interest"
version = 1
[[fields]]
name = "open_interest"
type = "decimal"
precision = 30
scale = 6
[[fields]]
name = "quantity_unit"
type = "string"
"#,
    );
    let path = dir.path().join("source.csv");
    fs::write(
        &path,
        "1700000000000,12345.678901,BTC\n1700000060000,12400.000000,BTC\n",
    )
    .unwrap();
    let source = SourceSpec {
        path,
        format: SourceFormat::Csv,
        container: crate::shared::io::container::SourceContainer::Plain,
        member: None,
        header: Some(false),
        delimiter: Some(",".to_owned()),
        ordering: Default::default(),
        input_sha256: None,
        input_size_bytes: None,
    };
    let mut mapping = BTreeMap::new();
    let mut ts = entry("");
    ts.source = None;
    ts.position = Some(0);
    mapping.insert("event_timestamp_ns".to_owned(), ts);
    let mut oi = entry("");
    oi.source = None;
    oi.position = Some(1);
    mapping.insert("open_interest".to_owned(), oi);
    let mut unit = entry("");
    unit.source = None;
    unit.position = Some(2);
    mapping.insert("quantity_unit".to_owned(), unit);
    let job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.open_interest",
        source,
        mapping,
    );
    let evidence = execute_custom_job(&job).expect("publication");
    assert_eq!(evidence["events_written"], 2);
    let batches = read_batches(&dir.path().join("out/dataset"));
    let oi = batches[0]
        .column_by_name("open_interest")
        .unwrap()
        .as_any()
        .downcast_ref::<Decimal128Array>()
        .unwrap();
    assert_eq!(oi.value(0), 12_345_678_901);
    assert_eq!(batches[0].num_rows(), 2);
}

#[test]
fn schema_validation_runs_before_reading_records() {
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    // Missing source file: validation must fail before the file is opened.
    let source = SourceSpec {
        path: dir.path().join("missing.csv"),
        format: SourceFormat::Csv,
        container: crate::shared::io::container::SourceContainer::Plain,
        member: None,
        header: Some(true),
        delimiter: None,
        ordering: Default::default(),
        input_sha256: None,
        input_size_bytes: None,
    };

    let mut job_doc = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        source,
        funding_mapping(),
    );
    job_doc.mapping.remove("funding_rate");
    job_doc.profile.fingerprint = String::new();
    let plan = CompiledPlan::compile_unpinned(&job_doc);
    let error = plan.expect_err("unmapped required field must fail");
    assert!(
        error
            .to_string()
            .contains("required canonical field 'funding_rate'"),
        "{error}"
    );

    // Reserved envelope mapping is rejected.
    let source = csv_source(
        dir.path(),
        "fundingTime,fundingRate,markPrice,nextFundingTime\n",
    );
    let mut job_doc = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        source,
        funding_mapping(),
    );
    job_doc.mapping.insert("exchange".to_owned(), entry("exch"));
    job_doc.profile.fingerprint = String::new();
    let error = CompiledPlan::compile_unpinned(&job_doc).expect_err("envelope mapping must fail");
    assert!(
        error.to_string().contains("supplied by the prepared job"),
        "{error}"
    );

    // Fingerprint mismatch is rejected.
    let mut job_doc = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        csv_source(
            dir.path(),
            "fundingTime,fundingRate,markPrice,nextFundingTime\n",
        ),
        funding_mapping(),
    );
    job_doc.canonical_schema.fingerprint = "b".repeat(64);
    let error =
        CompiledPlan::compile_unpinned(&job_doc).expect_err("fingerprint mismatch must fail");
    assert!(
        error.to_string().contains("fingerprint mismatch"),
        "{error}"
    );
}

#[test]
fn invalid_numeric_values_fail_the_job_under_failing_policy() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let source = csv_source(
        dir.path(),
        "fundingTime,fundingRate,markPrice,nextFundingTime\n\
         1700000000000,not-a-number,65000.5,1700028800000\n",
    );
    let job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        source,
        funding_mapping(),
    );
    let error = execute_custom_job(&job).expect_err("policy must fail the job");
    assert!(error.to_string().contains("integrity policy"), "{error}");
    // Failed jobs never leave a publication or staging directory behind.
    assert!(!dir.path().join("out/dataset").exists());
    assert!(!dir.path().join("out/.staging").exists());
}

#[test]
fn degrade_policy_publishes_accepted_records_and_reports_violations() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let source = csv_source(
        dir.path(),
        "fundingTime,fundingRate,markPrice,nextFundingTime\n\
         1700000000000,0.0001,65000.5,1700028800000\n\
         1699999999000,0.0002,65001.5,1700028800000\n\
         1700000005000,1.0000000000000000001,65002.5,1700028800000\n\
         1700000010000,0.0003,65003.5,1700028800000\n",
    );
    let mut job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        source,
        funding_mapping(),
    );
    job.integrity_policy = policy("degrade", Some(8));
    let evidence = execute_custom_job(&job).expect("degraded publication");
    assert_eq!(evidence["events_written"], 2);
    assert_eq!(evidence["integrity_status"], "degraded");
    assert_eq!(evidence["processing_metrics"]["rejected_records"], 2);
    assert_eq!(evidence["processing_metrics"]["accepted_records"], 2);
    let observations = &evidence["processing_metrics"]["observations"];
    assert_eq!(
        observations["timestamp_regression"]["violations"], 1,
        "{observations}"
    );
    assert_eq!(
        observations["invalid_record"]["violations"], 1,
        "{observations}"
    );
    // The regressed record is rejected before record validation, so only
    // three records reached the invalid-record check.
    assert_eq!(
        observations["invalid_record"]["eligible"], 3,
        "{observations}"
    );
    assert_eq!(
        observations["timestamp_regression"]["eligible"], 3,
        "{observations}"
    );
    assert_eq!(
        observations["parse_failure"]["eligible"], 4,
        "{observations}"
    );
}

#[test]
fn multiple_files_and_row_groups_are_published_and_verified() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let mut body = String::from("fundingTime,fundingRate,markPrice,nextFundingTime\n");
    for index in 0..200u64 {
        body.push_str(&format!(
            "{},0.{:016},65000.{},1700028800000\n",
            1_700_000_000_000 + index * 1000,
            index,
            index
        ));
    }
    let source = csv_source(dir.path(), &body);
    let mut job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        source,
        funding_mapping(),
    );
    job.resources = resources(dir.path(), 1024, 4096);
    let evidence = execute_custom_job(&job).expect("publication");
    assert_eq!(evidence["events_written"], 200);
    let files_written = evidence["files_written"].as_u64().unwrap();
    assert!(
        files_written > 1,
        "expected multiple files, got {files_written}"
    );
    let files = evidence["files"].as_array().unwrap();
    assert_eq!(files.len() as u64, files_written);
    let total_rows: u64 = files
        .iter()
        .map(|file| file["rows"].as_u64().unwrap())
        .sum();
    assert_eq!(total_rows, 200);
    let total_groups: u64 = files
        .iter()
        .map(|file| file["row_groups"].as_u64().unwrap())
        .sum();
    assert!(total_groups > 1, "expected multiple row groups");
    // The publication remains physically verifiable.
    verify_custom_publication(&dir.path().join("out/dataset")).unwrap();
}

#[test]
fn wide_decimal256_values_round_trip_exactly() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    use arrow_array::Decimal256Array;
    let dir = TempDir::new().unwrap();
    let schema = schema(
        r#"
schema_version = 1
[schema]
id = "wide_observation"
version = 1
[[fields]]
name = "value"
type = "decimal"
precision = 60
scale = 24
"#,
    );
    let source = csv_source(
        dir.path(),
        "ts,value\n1700000000000,123456789012345678901234567890.123456789012345678901234\n",
    );
    let mut mapping = BTreeMap::new();
    mapping.insert("event_timestamp_ns".to_owned(), entry("ts"));
    mapping.insert("value".to_owned(), entry("value"));
    let job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.wide_observation",
        source,
        mapping,
    );
    execute_custom_job(&job).expect("publication");
    let batches = read_batches(&dir.path().join("out/dataset"));
    let column = batches[0]
        .column_by_name("value")
        .unwrap()
        .as_any()
        .downcast_ref::<Decimal256Array>()
        .unwrap();
    assert_eq!(
        column.value(0).to_string(),
        "123456789012345678901234567890123456789012345678901234"
    );
    assert_eq!(column.precision(), 60);
    assert_eq!(column.scale(), 24);
}

#[test]
fn existing_destination_is_never_overwritten() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let source = csv_source(
        dir.path(),
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1700000000000,0.0001,1,\n",
    );
    let job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        source,
        funding_mapping(),
    );
    execute_custom_job(&job).expect("first publication");
    let second = execute_custom_job(&job).expect_err("second publication must be rejected");
    assert!(second.to_string().contains("already exists"), "{second}");
    // Change the destination while keeping the same physical path check.
    let mut third = job.clone();
    third.output.staging_path = dir.path().join("out/.staging3");
    third.output.dataset_path = dir.path().join("out/dataset");
    let error = execute_custom_job(&third).expect_err("existing dataset must be rejected");
    assert!(error.to_string().contains("already exists"), "{error}");
}

#[test]
fn physical_tampering_is_detected_by_verification() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let source = csv_source(
        dir.path(),
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1700000000000,0.0001,1,\n",
    );
    let job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        source,
        funding_mapping(),
    );
    execute_custom_job(&job).expect("publication");
    let root = dir.path().join("out/dataset");
    let original = fs::read(root.join("data/part-000000.parquet")).unwrap();
    let mut tampered = original.clone();
    tampered.push(0);
    fs::write(root.join("data/part-000000.parquet"), &tampered).unwrap();
    let error = verify_custom_publication(&root).expect_err("changed file must be detected");
    assert!(
        error.to_string().contains("size") || error.to_string().contains("digest"),
        "{error}"
    );
    fs::write(root.join("data/part-000000.parquet"), &original).unwrap();
    fs::remove_file(root.join("manifest.json")).unwrap();
    assert!(verify_custom_publication(&root).is_err());
}

#[test]
fn malformed_source_records_are_classified_per_policy() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let path = dir.path().join("source.jsonl");
    fs::write(
        &path,
        concat!(
            "{\"fundingTime\":1700000000000,\"fundingRate\":\"0.0001\"}\n",
            "{broken json}\n",
            "{\"fundingTime\":1700000001000,\"fundingRate\":\"0.0002\",\"markPrice\":\"1\"}\n",
        ),
    )
    .unwrap();
    let source = SourceSpec {
        path,
        format: SourceFormat::Jsonl,
        container: crate::shared::io::container::SourceContainer::Plain,
        member: None,
        header: None,
        delimiter: None,
        ordering: Default::default(),
        input_sha256: None,
        input_size_bytes: None,
    };
    let mut job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        source,
        funding_mapping(),
    );
    job.integrity_policy = policy("degrade", Some(8));
    let evidence = execute_custom_job(&job).expect("degraded publication");
    assert_eq!(evidence["processing_metrics"]["accepted_records"], 2);
    assert_eq!(evidence["events_written"], 2);
    assert_eq!(evidence["integrity_status"], "degraded");
    let observations = &evidence["processing_metrics"]["observations"];
    assert_eq!(
        observations["parse_failure"]["violations"], 1,
        "{observations}"
    );
    assert_eq!(
        observations["parse_failure"]["eligible"], 3,
        "{observations}"
    );
    assert_eq!(
        observations["invalid_record"]["violations"], 0,
        "{observations}"
    );
}

#[test]
fn profile_fingerprint_pins_mapping_but_not_job_destinations() {
    let first_dir = TempDir::new().unwrap();
    let second_dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let first = job(
        first_dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        csv_source(
            first_dir.path(),
            "fundingTime,fundingRate,markPrice,nextFundingTime\n1700000000000,0.0001,1,\n",
        ),
        funding_mapping(),
    );
    let mut second = job(
        second_dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        csv_source(
            second_dir.path(),
            "fundingTime,fundingRate,markPrice,nextFundingTime\n1700000000000,0.0001,1,\n",
        ),
        funding_mapping(),
    );
    second.job_id = 99;
    second.dataset_id = 123;
    second.output.staging_path = second_dir.path().join("out/other.staging");
    second.output.dataset_path = second_dir.path().join("out/other");
    assert_eq!(
        CompiledPlan::compile_unpinned(&first)
            .unwrap()
            .profile_fingerprint(),
        CompiledPlan::compile_unpinned(&second)
            .unwrap()
            .profile_fingerprint()
    );

    // A changed mapping changes the profile fingerprint and invalidates a stale pin.
    let mut changed = first.clone();
    changed.mapping.get_mut("funding_rate").unwrap().source = Some("rate".to_owned());
    let changed_fingerprint = CompiledPlan::compile_unpinned(&changed)
        .unwrap()
        .profile_fingerprint();
    assert_ne!(first.profile.fingerprint, changed_fingerprint);
    let error = CompiledPlan::compile(&changed).expect_err("stale pin must fail");
    assert!(
        error.to_string().contains("fingerprint mismatch"),
        "{error}"
    );

    // A different schema version is part of the fingerprint.
    let other_schema = crate::shared::canonical_schema::CanonicalSchema::parse_toml(
        &FUNDING_RATE.replace("\nversion = 1\n", "\nversion = 2\n"),
    )
    .unwrap();
    assert_ne!(
        changed_fingerprint,
        CompiledPlan::compile_unpinned(&job(
            second_dir.path(),
            &other_schema,
            "bybit.perpetual.linear.funding_rate",
            csv_source(
                second_dir.path(),
                "fundingTime,fundingRate,markPrice,nextFundingTime\n1700000000000,0.0001,1,\n",
            ),
            funding_mapping(),
        ))
        .unwrap()
        .profile_fingerprint()
    );
}

#[test]
fn gzip_csv_recording_is_supported_and_verified() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    use flate2::{Compression, write::GzEncoder};
    use std::io::Write;

    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let path = dir.path().join("source.csv.gz");
    let mut encoder = GzEncoder::new(Vec::new(), Compression::default());
    encoder
        .write_all(b"fundingTime,fundingRate,markPrice,nextFundingTime\n1700000000000,0.0001,65000.5,1700028800000\n")
        .unwrap();
    fs::write(&path, encoder.finish().unwrap()).unwrap();
    let source = SourceSpec {
        path,
        format: SourceFormat::Csv,
        container: crate::shared::io::container::SourceContainer::Gzip,
        member: None,
        header: Some(true),
        delimiter: None,
        ordering: Default::default(),
        input_sha256: None,
        input_size_bytes: None,
    };
    let job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        source,
        funding_mapping(),
    );
    let evidence = execute_custom_job(&job).expect("publication");
    assert_eq!(evidence["events_written"], 1);
    assert_eq!(evidence["input"]["container"], "gzip");
    verify_custom_publication(&dir.path().join("out/dataset")).unwrap();
}

static VERIFICATION_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());

#[test]
fn successful_normalization_verifies_exactly_once() {
    let _guard = VERIFICATION_LOCK.lock().unwrap();
    // Instrumented build only: production carries no counters.
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let source = csv_source(
        dir.path(),
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1700000000000,0.0001,65000.5,1700028800000\n",
    );
    let job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        source,
        funding_mapping(),
    );
    let before = super::verify::verification_count();
    let evidence = execute_custom_job(&job).expect("publication");
    let after = super::verify::verification_count();
    assert_eq!(
        after - before,
        1,
        "verification must run exactly once per successful job"
    );
    // The evidence comes from that single verification pass; re-verifying from
    // disk reproduces the same authoritative document.
    let audit_before = super::verify::verification_count();
    let verified = verify_custom_publication(&dir.path().join("out/dataset")).unwrap();
    assert_eq!(verified["manifest_sha256"], evidence["manifest_sha256"]);
    assert_eq!(
        super::verify::verification_count() - audit_before,
        1,
        "explicit re-verification is a separate audit pass"
    );
}

#[test]
fn failed_jobs_never_verify_or_publish() {
    let _guard = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let source = csv_source(
        dir.path(),
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1700000000000,not-a-number,1,\n",
    );
    let job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        source,
        funding_mapping(),
    );
    let before = super::verify::verification_count();
    assert!(execute_custom_job(&job).is_err());
    assert_eq!(super::verify::verification_count() - before, 0);
    assert!(!dir.path().join("out/dataset").exists());
}

#[test]
fn manifest_file_digests_match_independent_recomputation() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let source = csv_source(
        dir.path(),
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1700000000000,0.0001,65000.5,1700028800000\n",
    );
    let job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        source,
        funding_mapping(),
    );
    let evidence = execute_custom_job(&job).expect("publication");
    for file in evidence["files"].as_array().unwrap() {
        let path = dir
            .path()
            .join("out/dataset")
            .join(file["path"].as_str().unwrap());
        let digest = crate::historical::normalize::manifest::file_sha256(&path).unwrap();
        assert_eq!(digest, file["sha256"].as_str().unwrap());
    }
}

#[test]
fn pinned_input_detects_changed_recording_in_one_pass() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let source = csv_source(
        dir.path(),
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1700000000000,0.0001,65000.5,1700028800000\n",
    );
    let mut job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        source,
        funding_mapping(),
    );
    job.source.input_sha256 = Some("a".repeat(64));
    let error = execute_custom_job(&job).expect_err("pinned digest must reject changed bytes");
    assert!(
        error.to_string().contains("changed since registration"),
        "{error}"
    );
    assert!(!dir.path().join("out/dataset").exists());
}

#[test]
fn windowed_integrity_policy_reuses_shared_evaluator() {
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    // Hour 0 (1_700_000_000_000 ms) holds one regression among six ordering
    // observations; hour 1 is clean. An hourly rate threshold of 0.10 is
    // exceeded only inside hour 0.
    let source = csv_source(
        dir.path(),
        "fundingTime,fundingRate,markPrice,nextFundingTime\n\
         1700000000000,0.0001,1,\n\
         1700000001000,0.0001,1,\n\
         1700000000500,0.0001,1,\n\
         1700000002000,0.0001,1,\n\
         1700000003000,0.0001,1,\n\
         1700000003500,0.0001,1,\n\
         1700003600000,0.0001,1,\n\
         1700003601000,0.0001,1,\n",
    );
    let mut job = job(
        dir.path(),
        &schema,
        "bybit.perpetual.linear.funding_rate",
        source,
        funding_mapping(),
    );
    let policy: crate::shared::historical::IntegrityPolicy =
        serde_json::from_value(serde_json::json!({
            "enabled": true,
            "parse_failure": {"action": "degrade", "max_count": 10},
            "invalid_record": {"action": "degrade", "max_count": 10},
            "sequence_gap": {"action": "degrade", "max_count": 10},
            "timestamp_regression": {
                "action": "degrade",
                "windows": {"hourly": {"max_rate": 0.10, "minimum_samples": 2}}
            },
            "missing_snapshot": {"action": "degrade", "max_count": 10},
            "invalid_book": {"action": "degrade", "max_count": 10},
            "transformation_failure": {"action": "degrade", "max_count": 10}
        }))
        .expect("windowed policy");
    job.integrity_policy = policy;
    // Exceeding an event-time window threshold is a policy failure under the
    // shared evaluator; the message names the window threshold.
    let error = execute_custom_job(&job).expect_err("hourly window must fail");
    assert!(
        error
            .to_string()
            .contains("integrity time-window rate exceeded"),
        "{error}"
    );
    assert!(!dir.path().join("out/dataset").exists());
}

#[test]
fn recording_inspection_digest_covers_the_complete_stream() {
    let dir = TempDir::new().unwrap();
    let mut body = String::from("t,v\n");
    for index in 0..500u64 {
        body.push_str(&format!("{index},0.{index:018}\n"));
    }
    let path = dir.path().join("recording.csv");
    fs::write(&path, &body).unwrap();
    let request = super::inspect::RecordingInspectRequest {
        path: path.to_string_lossy().into_owned(),
        format: super::config::SourceFormat::Csv,
        container: crate::shared::io::container::SourceContainer::Plain,
        member: None,
        header: Some(true),
        delimiter: None,
        sample_records: Some(2),
    };
    let evidence = super::inspect::inspect_recording(&request).expect("inspection");
    let expected = crate::historical::normalize::manifest::file_sha256(&path).unwrap();
    assert_eq!(evidence.sha256, expected);
    assert_eq!(evidence.size_bytes, fs::metadata(&path).unwrap().len());
    assert_eq!(evidence.sample_records, 2);
    assert_eq!(evidence.columns, vec!["t".to_owned(), "v".to_owned()]);
}

#[test]
fn recording_inspection_rejects_invalid_requests() {
    let dir = TempDir::new().unwrap();
    let path = dir.path().join("recording.csv");
    fs::write(&path, "t,v\n1,2\n").unwrap();
    let base = super::inspect::RecordingInspectRequest {
        path: path.to_string_lossy().into_owned(),
        format: super::config::SourceFormat::Csv,
        container: crate::shared::io::container::SourceContainer::Plain,
        member: None,
        header: Some(true),
        delimiter: None,
        sample_records: None,
    };
    let mut bad = base;
    bad.delimiter = Some(",,".to_owned());
    assert!(super::inspect::inspect_recording(&bad).is_err());
    let missing = super::inspect::RecordingInspectRequest {
        path: dir
            .path()
            .join("missing.csv")
            .to_string_lossy()
            .into_owned(),
        format: super::config::SourceFormat::Csv,
        container: crate::shared::io::container::SourceContainer::Plain,
        member: None,
        header: Some(true),
        delimiter: None,
        sample_records: None,
    };
    assert!(super::inspect::inspect_recording(&missing).is_err());
}

// -----------------------------------------------------------------------------
// Merge correctness regressions
// -----------------------------------------------------------------------------

use super::merge::{
    CanonicalMergeJob, MergeInput, MergeOutput, MergeSchemaPin, execute_canonical_merge,
};

struct PublishedInput {
    root: std::path::PathBuf,
    manifest_sha256: String,
    rows: u64,
    dataset_id: u64,
}

#[allow(clippy::too_many_arguments)]
fn publish_input(
    base: &Path,
    name: &str,
    schema: &CanonicalSchema,
    profile_id: &str,
    body: &str,
    stream: (&str, i64, &str, &str),
    integrity: Option<IntegrityPolicy>,
    job_id: u64,
    dataset_id: u64,
) -> PublishedInput {
    let root = base.join(name);
    fs::create_dir_all(&root).unwrap();
    let source = csv_source(&root, body);
    let mut document = job(&root, schema, profile_id, source, funding_mapping());
    document.job_id = job_id;
    document.dataset_id = dataset_id;
    document.stream = StreamContext {
        exchange: stream.0.to_owned(),
        instrument_id: stream.1,
        symbol: stream.2.to_owned(),
        stream_id: stream.3.to_owned(),
    };
    if let Some(policy) = integrity {
        document.integrity_policy = policy;
    }
    let evidence = execute_custom_job(&document).expect("input publication");
    PublishedInput {
        root: document.output.dataset_path.clone(),
        manifest_sha256: evidence["manifest_sha256"].as_str().unwrap().to_owned(),
        rows: evidence["events_written"].as_u64().unwrap(),
        dataset_id,
    }
}

fn merge_job(
    base: &Path,
    name: &str,
    schema: &CanonicalSchema,
    inputs: &[&PublishedInput],
) -> CanonicalMergeJob {
    let mut resources = resources(base, 1 << 20, 1 << 24);
    resources.scratch_path = base.join("merge-scratch");
    CanonicalMergeJob {
        protocol_version: 1,
        kind: "canonical_custom_merge".to_owned(),
        job_id: 500,
        dataset_id: 900,
        instrument_namespace: Some("local".to_owned()),
        canonical_schema: MergeSchemaPin {
            id: schema.id.clone(),
            version: schema.version,
            fingerprint: schema.fingerprint(),
            document: serde_json::to_value(schema.document()).unwrap(),
        },
        inputs: inputs
            .iter()
            .map(|input| MergeInput {
                path: input.root.clone(),
                manifest_sha256: input.manifest_sha256.clone(),
                dataset_id: Some(input.dataset_id),
            })
            .collect(),
        output: MergeOutput {
            staging_path: base.join(name).join("out/.staging"),
            dataset_path: base.join(name).join("out/dataset"),
        },
        resources,
        integrity_policy: policy("fail", Some(0)),
    }
}

fn read_publication_batches(root: &Path) -> Vec<arrow_array::RecordBatch> {
    use parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder;
    let manifest: serde_json::Value =
        serde_json::from_slice(&fs::read(root.join("manifest.json")).unwrap()).unwrap();
    let mut batches = Vec::new();
    for file in manifest["files"].as_array().unwrap() {
        let path = root.join(file["path"].as_str().unwrap());
        let builder =
            ParquetRecordBatchReaderBuilder::try_new(fs::File::open(path).unwrap()).unwrap();
        for batch in builder.build().unwrap() {
            batches.push(batch.unwrap());
        }
    }
    batches
}

fn row_column_i64(batches: &[arrow_array::RecordBatch], column: &str) -> Vec<i64> {
    let mut values = Vec::new();
    for batch in batches {
        let array = batch
            .column_by_name(column)
            .unwrap()
            .as_any()
            .downcast_ref::<Int64Array>()
            .unwrap();
        for index in 0..batch.num_rows() {
            values.push(array.value(index));
        }
    }
    values
}

fn fixture_input(base: &Path, name: &str) -> PublishedInput {
    publish_input(
        base,
        name,
        &schema(FUNDING_RATE),
        "bybit.perpetual.linear.funding_rate",
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1700000000000,0.0001,1,\n",
        (
            "bybit",
            1,
            "BTCUSDT",
            "bybit.perpetual.linear.BTCUSDT.funding_rate",
        ),
        None,
        70,
        11,
    )
}

#[test]
fn merge_selects_deterministic_tie_order_across_inputs() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let first = publish_input(
        dir.path(),
        "first",
        &schema,
        "bybit.perpetual.linear.funding_rate",
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1000,0.0001,1,\n3000,0.0001,1,\n",
        (
            "bybit",
            1,
            "BTCUSDT",
            "bybit.perpetual.linear.BTCUSDT.funding_rate",
        ),
        None,
        71,
        11,
    );
    let second = publish_input(
        dir.path(),
        "second",
        &schema,
        "binance.perpetual.linear.funding_rate",
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1500,0.0002,2,\n3000,0.0002,2,\n",
        (
            "binance",
            2,
            "ETHUSDT",
            "binance.perpetual.linear.ETHUSDT.funding_rate",
        ),
        None,
        72,
        12,
    );
    // The later input is intentionally first in the job: equal timestamps
    // follow input ordinal, never input path, stream name or arrival order.
    let job = merge_job(dir.path(), "ordered", &schema, &[&second, &first]);
    let evidence = execute_canonical_merge(&job).expect("merge");
    assert_eq!(evidence["events_written"], 4);
    let batches = read_publication_batches(&job.output.dataset_path);
    let timestamps = row_column_i64(&batches, "event_timestamp_ns");
    assert_eq!(
        timestamps,
        vec![1_000_000_000, 1_500_000_000, 3_000_000_000, 3_000_000_000]
    );
    let instruments = row_column_i64(&batches, "instrument_id");
    // At t=3s the first declared input (instrument 2) precedes the second.
    assert_eq!(instruments, vec![1, 2, 2, 1]);
}

#[test]
fn merge_preserves_complete_nested_multi_stream_lineage() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let stream_a = "bybit.perpetual.linear.BTCUSDT.funding_rate";
    let stream_b = "binance.perpetual.linear.ETHUSDT.funding_rate";
    let stream_c = "bybit.perpetual.linear.SOLUSDT.funding_rate";
    let a1 = publish_input(
        dir.path(),
        "a1",
        &schema,
        "bybit.perpetual.linear.funding_rate",
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1000,0.0001,1,\n2000,0.0001,1,\n",
        ("bybit", 1, "BTCUSDT", stream_a),
        None,
        73,
        11,
    );
    let a2 = publish_input(
        dir.path(),
        "a2",
        &schema,
        "bybit.perpetual.linear.funding_rate",
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1500,0.0002,1,\n",
        ("bybit", 1, "BTCUSDT", stream_a),
        None,
        74,
        13,
    );
    let b = publish_input(
        dir.path(),
        "b",
        &schema,
        "binance.perpetual.linear.funding_rate",
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1200,0.0003,2,\n2200,0.0003,2,\n",
        ("binance", 2, "ETHUSDT", stream_b),
        None,
        75,
        14,
    );
    let c = publish_input(
        dir.path(),
        "c",
        &schema,
        "bybit.perpetual.linear.funding_rate",
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1800,0.0004,3,\n",
        ("bybit", 3, "SOLUSDT", stream_c),
        None,
        76,
        15,
    );

    let first_merge = merge_job(dir.path(), "ab", &schema, &[&a1, &a2, &b]);
    let first_evidence = execute_canonical_merge(&first_merge).expect("first merge");
    let first_manifest: serde_json::Value = serde_json::from_slice(
        &fs::read(first_merge.output.dataset_path.join("manifest.json")).unwrap(),
    )
    .unwrap();
    assert_eq!(first_manifest["events_written"], 5);
    let first_streams = first_manifest["streams"].as_array().unwrap();
    assert_eq!(first_streams.len(), 2);
    assert_eq!(first_streams[0]["stream_id"], stream_b);
    assert_eq!(first_streams[0]["rows"], 2);
    assert_eq!(first_streams[1]["stream_id"], stream_a);
    assert_eq!(first_streams[1]["rows"], 3);
    assert_eq!(
        first_manifest["resolved_instruments"]
            .as_array()
            .unwrap()
            .len(),
        2
    );

    let merged_input = PublishedInput {
        root: first_merge.output.dataset_path.clone(),
        manifest_sha256: first_evidence["manifest_sha256"]
            .as_str()
            .unwrap()
            .to_owned(),
        rows: 5,
        dataset_id: 99,
    };
    let second_merge = merge_job(dir.path(), "abc", &schema, &[&merged_input, &c]);
    let evidence = execute_canonical_merge(&second_merge).expect("nested merge");
    assert_eq!(evidence["events_written"], 6);
    let manifest: serde_json::Value = serde_json::from_slice(
        &fs::read(second_merge.output.dataset_path.join("manifest.json")).unwrap(),
    )
    .unwrap();
    let streams = manifest["streams"].as_array().unwrap();
    assert_eq!(streams.len(), 3);
    let mut rows_by_stream = BTreeMap::new();
    for stream in streams {
        rows_by_stream.insert(
            stream["stream_id"].as_str().unwrap().to_owned(),
            stream["rows"].as_u64().unwrap(),
        );
        assert!(stream["instrument"].is_object(), "{stream}");
        assert_eq!(stream["directory"], "data");
    }
    assert_eq!(rows_by_stream.get(stream_a), Some(&3));
    assert_eq!(rows_by_stream.get(stream_b), Some(&2));
    assert_eq!(rows_by_stream.get(stream_c), Some(&1));
    let instruments: Vec<i64> = manifest["resolved_instruments"]
        .as_array()
        .unwrap()
        .iter()
        .map(|entry| entry["instrument"]["instrument_id"].as_i64().unwrap())
        .collect();
    // Resolved instruments are ordered deterministically by exchange, instrument id, symbol.
    assert_eq!(instruments, vec![2, 1, 3]);

    let merge_inputs = manifest["merge_inputs"].as_array().unwrap();
    assert_eq!(merge_inputs.len(), 2);
    let nested = &merge_inputs[0];
    assert_eq!(nested["dataset_id"], 99);
    assert_eq!(nested["rows"], 5);
    assert_eq!(nested["streams"].as_array().unwrap().len(), 2);
    assert_eq!(nested["recordings"].as_array().unwrap().len(), 3);
    let ancestors = nested["source_publications"].as_array().unwrap();
    assert_eq!(ancestors.len(), 3);
    let ancestor_paths: Vec<&str> = ancestors
        .iter()
        .map(|entry| entry["path"].as_str().unwrap())
        .collect();
    for expected in [&a1, &a2, &b] {
        assert!(
            ancestor_paths.contains(&expected.root.to_string_lossy().as_ref()),
            "{ancestor_paths:?}"
        );
    }
    assert!(ancestors.iter().all(|entry| {
        entry["manifest_sha256"]
            .as_str()
            .is_some_and(|digest| digest.len() == 64)
    }));
    let leaf = &merge_inputs[1];
    assert_eq!(leaf["streams"].as_array().unwrap().len(), 1);
    assert_eq!(leaf["recordings"].as_array().unwrap().len(), 1);
    assert!(leaf["source_publications"].as_array().unwrap().is_empty());
    assert_eq!(evidence["streams"].as_array().unwrap().len(), 3);
    assert_eq!(
        evidence["merge_inputs"][0]["recordings"]
            .as_array()
            .unwrap()
            .len(),
        3
    );
    assert_eq!(
        evidence["merge_inputs"][0]["source_publications"]
            .as_array()
            .unwrap()
            .len(),
        3
    );
}

#[test]
fn merge_verifies_physical_inputs_before_creating_staging() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    // Missing physical file.
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let a = fixture_input(dir.path(), "a");
    let b = fixture_input(dir.path(), "b");
    fs::remove_file(a.root.join("data/part-000000.parquet")).unwrap();
    let job = merge_job(dir.path(), "missing", &schema, &[&a, &b]);
    let error = execute_canonical_merge(&job).expect_err("missing file must fail");
    assert!(
        error.to_string().contains("No such file") || error.to_string().contains("missing"),
        "{error}"
    );
    assert!(!job.output.staging_path.exists());
    assert!(!job.output.dataset_path.exists());

    // Same-size byte tampering changes the content digest.
    let dir = TempDir::new().unwrap();
    let a = fixture_input(dir.path(), "a");
    let b = fixture_input(dir.path(), "b");
    let parquet_path = a.root.join("data/part-000000.parquet");
    let mut bytes = fs::read(&parquet_path).unwrap();
    let last = bytes.len() - 1;
    bytes[last] ^= 0xff;
    fs::write(&parquet_path, &bytes).unwrap();
    let job = merge_job(dir.path(), "digest", &schema, &[&a, &b]);
    let error = execute_canonical_merge(&job).expect_err("digest tamper must fail");
    assert!(error.to_string().contains("digest"), "{error}");
    assert!(!job.output.staging_path.exists());
    assert!(!job.output.dataset_path.exists());

    // Substituting another physically valid publication is rejected.
    let dir = TempDir::new().unwrap();
    let a = publish_input(
        dir.path(),
        "a",
        &schema,
        "bybit.perpetual.linear.funding_rate",
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1000,0.0001,1,\n",
        (
            "bybit",
            1,
            "BTCUSDT",
            "bybit.perpetual.linear.BTCUSDT.funding_rate",
        ),
        None,
        70,
        11,
    );
    let b = publish_input(
        dir.path(),
        "b",
        &schema,
        "bybit.perpetual.linear.funding_rate",
        "fundingTime,fundingRate,markPrice,nextFundingTime\n2000,0.0002,2,\n3000,0.0003,3,\n",
        (
            "bybit",
            1,
            "BTCUSDT",
            "bybit.perpetual.linear.BTCUSDT.funding_rate",
        ),
        None,
        71,
        12,
    );
    fs::copy(
        b.root.join("data/part-000000.parquet"),
        a.root.join("data/part-000000.parquet"),
    )
    .unwrap();
    let job = merge_job(dir.path(), "substituted", &schema, &[&a, &b]);
    let error = execute_canonical_merge(&job).expect_err("substituted parquet must fail");
    assert!(
        error.to_string().contains("size")
            || error.to_string().contains("digest")
            || error.to_string().contains("row count"),
        "{error}"
    );
    assert!(!job.output.staging_path.exists());
    assert!(!job.output.dataset_path.exists());

    // A manifest whose pinned digest matches but whose physical row accounting
    // disagrees with the Parquet file is rejected.
    let dir = TempDir::new().unwrap();
    let a = fixture_input(dir.path(), "a");
    let b = fixture_input(dir.path(), "b");
    let manifest_path = a.root.join("manifest.json");
    let mut manifest: serde_json::Value =
        serde_json::from_slice(&fs::read(&manifest_path).unwrap()).unwrap();
    let original_rows = manifest["files"][0]["rows"].as_u64().unwrap();
    manifest["files"][0]["rows"] = serde_json::json!(original_rows + 1);
    let tampered_manifest = serde_json::to_vec(&manifest).unwrap();
    fs::write(&manifest_path, &tampered_manifest).unwrap();
    let tampered_sha = super::manifest::sha256_bytes(&tampered_manifest);
    let mut tampered_input = PublishedInput {
        root: a.root.clone(),
        manifest_sha256: tampered_sha,
        rows: a.rows,
        dataset_id: a.dataset_id,
    };
    tampered_input.root = a.root.clone();
    let job = merge_job(dir.path(), "accounting", &schema, &[&tampered_input, &b]);
    let error = execute_canonical_merge(&job).expect_err("row accounting mismatch must fail");
    assert!(
        error.to_string().contains("row count") || error.to_string().contains("disagrees"),
        "{error}"
    );
    assert!(!job.output.staging_path.exists());
    assert!(!job.output.dataset_path.exists());

    // A stale pinned manifest digest fails before physical verification.
    let dir = TempDir::new().unwrap();
    let a = fixture_input(dir.path(), "a");
    let b = fixture_input(dir.path(), "b");
    let mut stale = PublishedInput {
        root: a.root.clone(),
        manifest_sha256: "0".repeat(64),
        rows: a.rows,
        dataset_id: a.dataset_id,
    };
    stale.root = a.root.clone();
    let job = merge_job(dir.path(), "stale", &schema, &[&stale, &b]);
    let error = execute_canonical_merge(&job).expect_err("stale pin must fail");
    assert!(
        error.to_string().contains("changed since preparation"),
        "{error}"
    );
    assert!(!job.output.staging_path.exists());
    assert!(!job.output.dataset_path.exists());
}

#[test]
fn merge_staging_cleanup_only_removes_owned_directories() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let a = fixture_input(dir.path(), "a");
    let b = fixture_input(dir.path(), "b");
    let job = merge_job(dir.path(), "existing", &schema, &[&a, &b]);
    fs::create_dir_all(&job.output.staging_path).unwrap();
    let sentinel = job.output.staging_path.join("owned-elsewhere");
    fs::write(&sentinel, b"keep").unwrap();

    let error = execute_canonical_merge(&job).expect_err("existing staging must be rejected");
    assert!(error.to_string().contains("already exists"), "{error}");
    assert!(
        sentinel.is_file(),
        "pre-existing staging content must not be deleted"
    );
    assert!(!job.output.dataset_path.exists());
}

#[test]
fn merge_bounds_concurrency_memory_and_scratch_and_cleans_up() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let mut inputs = Vec::new();
    for index in 0..5u64 {
        inputs.push(publish_input(
            dir.path(),
            &format!("input-{index}"),
            &schema,
            "bybit.perpetual.linear.funding_rate",
            &format!(
                "fundingTime,fundingRate,markPrice,nextFundingTime\n{},0.0001,{},\n{},0.0002,{},\n",
                10_000 + index * 100,
                index,
                10_050 + index * 100,
                index
            ),
            (
                "bybit",
                1,
                "BTCUSDT",
                "bybit.perpetual.linear.BTCUSDT.funding_rate",
            ),
            None,
            80 + index,
            20 + index,
        ));
    }
    let refs: Vec<&PublishedInput> = inputs.iter().collect();
    let mut job = merge_job(dir.path(), "bounded", &schema, &refs);
    job.resources.normalization_limits.open_files = 4;
    let evidence = execute_canonical_merge(&job).expect("bounded multi-pass merge");
    assert_eq!(evidence["events_written"], 10);
    assert_eq!(evidence["processing_metrics"]["fan_in"], 2);
    assert_eq!(evidence["processing_metrics"]["merge_passes"], 3);
    assert!(
        evidence["processing_metrics"]["scratch_bytes"]
            .as_u64()
            .unwrap()
            > 0
    );
    let manifest: serde_json::Value =
        serde_json::from_slice(&fs::read(job.output.dataset_path.join("manifest.json")).unwrap())
            .unwrap();
    let streams = manifest["streams"].as_array().unwrap();
    assert_eq!(streams.len(), 1);
    assert_eq!(streams[0]["rows"], 10);
    assert_eq!(streams[0]["sources"].as_array().unwrap().len(), 5);
    let timestamps = row_column_i64(
        &read_publication_batches(&job.output.dataset_path),
        "event_timestamp_ns",
    );
    let mut sorted = timestamps.clone();
    sorted.sort_unstable();
    assert_eq!(timestamps, sorted);
    assert!(!job.output.staging_path.exists());
    let scratch_root = dir.path().join("merge-scratch");
    assert!(!scratch_root.join("canonical-merge-500-900").exists());
    assert_eq!(fs::read_dir(&scratch_root).unwrap().count(), 0);

    // Insufficient scratch space fails before publication and cleans scratch.
    let scratch_dir = TempDir::new().unwrap();
    let mut small = Vec::new();
    for index in 0..3u64 {
        small.push(publish_input(
            scratch_dir.path(),
            &format!("input-{index}"),
            &schema,
            "bybit.perpetual.linear.funding_rate",
            &format!(
                "fundingTime,fundingRate,markPrice,nextFundingTime\n{},0.0001,{},\n",
                20_000 + index * 100,
                index
            ),
            (
                "bybit",
                1,
                "BTCUSDT",
                "bybit.perpetual.linear.BTCUSDT.funding_rate",
            ),
            None,
            90 + index,
            30 + index,
        ));
    }
    let small_refs: Vec<&PublishedInput> = small.iter().collect();
    let mut tight = merge_job(scratch_dir.path(), "tight", &schema, &small_refs);
    tight.resources.normalization_limits.open_files = 4;
    tight.resources.scratch_budget_bytes = 1;
    let error = execute_canonical_merge(&tight).expect_err("scratch budget must fail");
    assert!(error.to_string().contains("scratch budget"), "{error}");
    assert!(!tight.output.staging_path.exists());
    assert!(!tight.output.dataset_path.exists());
    assert!(
        !scratch_dir
            .path()
            .join("merge-scratch/canonical-merge-500-900")
            .exists()
    );

    // Too few descriptors and impossible memory budgets are rejected up front.
    let mut descriptors = merge_job(scratch_dir.path(), "descriptors", &schema, &small_refs);
    descriptors.resources.normalization_limits.open_files = 2;
    let error = execute_canonical_merge(&descriptors).expect_err("descriptor budget must fail");
    assert!(error.to_string().contains("open_files"), "{error}");
    assert!(!descriptors.output.staging_path.exists());
    let mut memory = merge_job(scratch_dir.path(), "memory", &schema, &small_refs);
    memory.resources.memory_budget_bytes = 1024;
    let error = execute_canonical_merge(&memory).expect_err("memory budget must fail");
    assert!(error.to_string().contains("memory_budget_bytes"), "{error}");
    assert!(!memory.output.staging_path.exists());
}

#[test]
fn merge_propagates_degraded_source_integrity_through_nesting() {
    let _verification_serial = VERIFICATION_LOCK.lock().unwrap();
    let dir = TempDir::new().unwrap();
    let schema = schema(FUNDING_RATE);
    let degraded = publish_input(
        dir.path(),
        "degraded",
        &schema,
        "bybit.perpetual.linear.funding_rate",
        "fundingTime,fundingRate,markPrice,nextFundingTime\n\
         1700000000000,0.0001,1,\n\
         1699999999000,0.0002,1,\n\
         1700000005000,1.0000000000000000001,1,\n\
         1700000010000,0.0003,1,\n",
        (
            "bybit",
            1,
            "BTCUSDT",
            "bybit.perpetual.linear.BTCUSDT.funding_rate",
        ),
        Some(policy("degrade", Some(8))),
        91,
        31,
    );
    assert_eq!(degraded.rows, 2);
    let degraded_manifest: serde_json::Value =
        serde_json::from_slice(&fs::read(degraded.root.join("manifest.json")).unwrap()).unwrap();
    assert_eq!(degraded_manifest["integrity_status"], "degraded");

    let clean_a = publish_input(
        dir.path(),
        "clean-a",
        &schema,
        "binance.perpetual.linear.funding_rate",
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1700000005000,0.0004,2,\n",
        (
            "binance",
            2,
            "ETHUSDT",
            "binance.perpetual.linear.ETHUSDT.funding_rate",
        ),
        None,
        92,
        32,
    );
    let clean_b = publish_input(
        dir.path(),
        "clean-b",
        &schema,
        "bybit.perpetual.linear.funding_rate",
        "fundingTime,fundingRate,markPrice,nextFundingTime\n1700000020000,0.0005,3,\n",
        (
            "bybit",
            3,
            "SOLUSDT",
            "bybit.perpetual.linear.SOLUSDT.funding_rate",
        ),
        None,
        93,
        33,
    );

    // Clean inputs merge to an ok publication.
    let clean_job = merge_job(dir.path(), "clean-merge", &schema, &[&clean_a, &clean_b]);
    let clean_evidence = execute_canonical_merge(&clean_job).expect("clean merge");
    assert_eq!(clean_evidence["integrity_status"], "ok");
    assert_eq!(clean_evidence["integrity_evaluation"]["status"], "clean");
    assert_eq!(
        clean_evidence["integrity_evaluation"]["degraded_by_source"],
        false
    );
    assert_eq!(
        clean_evidence["integrity_evaluation"]["source_integrity"]["degraded_inputs"],
        0
    );

    // A degraded input can never be promoted to an ok merge output.
    let mixed_job = merge_job(dir.path(), "mixed", &schema, &[&degraded, &clean_a]);
    let mixed_evidence = execute_canonical_merge(&mixed_job).expect("mixed merge");
    assert_eq!(mixed_evidence["integrity_status"], "degraded");
    assert_eq!(mixed_evidence["integrity_evaluation"]["status"], "degraded");
    assert_eq!(mixed_evidence["events_written"], 3);
    assert_eq!(
        mixed_evidence["integrity_evaluation"]["merge_level_status"],
        "ok"
    );
    assert_eq!(
        mixed_evidence["integrity_evaluation"]["degraded_by_source"],
        true
    );
    assert_eq!(
        mixed_evidence["integrity_evaluation"]["source_integrity"]["degraded_inputs"],
        1
    );
    assert_eq!(
        mixed_evidence["integrity_evaluation"]["source_integrity"]["inputs"][0]["integrity_status"],
        "degraded"
    );
    let mixed_manifest: serde_json::Value = serde_json::from_slice(
        &fs::read(mixed_job.output.dataset_path.join("manifest.json")).unwrap(),
    )
    .unwrap();
    assert_eq!(mixed_manifest["integrity_status"], "degraded");
    assert_eq!(
        mixed_manifest["integrity_evaluation"]["degraded_by_source"],
        true
    );

    // Nested merges keep propagating the degraded source without double counting.
    let mixed_input = PublishedInput {
        root: mixed_job.output.dataset_path.clone(),
        manifest_sha256: mixed_evidence["manifest_sha256"]
            .as_str()
            .unwrap()
            .to_owned(),
        rows: 3,
        dataset_id: 40,
    };
    let nested_job = merge_job(
        dir.path(),
        "nested-degraded",
        &schema,
        &[&mixed_input, &clean_b],
    );
    let nested_evidence = execute_canonical_merge(&nested_job).expect("nested degraded merge");
    assert_eq!(nested_evidence["integrity_status"], "degraded");
    assert_eq!(
        nested_evidence["integrity_evaluation"]["merge_level_status"],
        "ok"
    );
    assert_eq!(
        nested_evidence["integrity_evaluation"]["source_integrity"]["degraded_inputs"],
        1
    );
    assert_eq!(
        nested_evidence["integrity_evaluation"]["source_integrity"]["inputs"][0]["integrity_status"],
        "degraded"
    );
    assert_eq!(
        nested_evidence["integrity_evaluation"]["source_integrity"]["inputs"][1]["integrity_status"],
        "ok"
    );
    assert_eq!(nested_evidence["events_written"], 4);
}
