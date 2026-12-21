//! Typed Arrow column builders and Parquet publication for custom schemas.
//!
//! Columns are appended from precomputed typed values; no dynamic row
//! encoding, JSON serialization or per-event schema lookup takes place.

use std::{
    fs::{self, File},
    path::{Path, PathBuf},
    sync::Arc,
};

use arrow_array::{
    ArrayRef, RecordBatch,
    builder::{
        BinaryBuilder, BooleanBuilder, Decimal128Builder, Decimal256Builder, Float32Builder,
        Float64Builder, Int8Builder, Int16Builder, Int32Builder, Int64Builder, StringBuilder,
        TimestampNanosecondBuilder, UInt8Builder, UInt16Builder, UInt32Builder, UInt64Builder,
    },
};
use arrow_schema::SchemaRef;
use parquet::{
    arrow::ArrowWriter,
    basic::{Compression, ZstdLevel},
    file::properties::WriterProperties,
};

use crate::{
    historical::normalize::custom::config::StreamContext,
    shared::{
        canonical_schema::{CanonicalSchema, ENVELOPE_COLUMNS, FieldKind, Scalar, arrow_data_type},
        error::{FinThesisError, Result},
        persistence::config::ParquetResourceConfig,
    },
};

fn invalid(message: impl Into<String>) -> FinThesisError {
    FinThesisError::InvalidConfiguration(message.into())
}

/// One record ready to be appended to the column builders.
#[derive(Debug, Default)]
pub struct RowValues {
    pub event_timestamp_ns: i64,
    pub system_timestamp_ns: Option<i64>,
    pub payload: Vec<Option<Scalar>>,
}

impl RowValues {
    pub fn clear(&mut self) {
        self.system_timestamp_ns = None;
        self.payload.fill(None);
    }
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct CustomWriterMetrics {
    pub rows_written: u64,
    pub files_written: u64,
    pub row_groups_written: u64,
    pub start_timestamp_ns: Option<i64>,
    pub end_timestamp_ns: Option<i64>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct WrittenFile {
    pub path: String,
    pub rows: u64,
    pub size_bytes: u64,
    pub row_groups: u64,
    pub start_timestamp_ns: Option<i64>,
    pub end_timestamp_ns: Option<i64>,
}

enum ColumnBuilder {
    Boolean(BooleanBuilder),
    Int8(Int8Builder),
    Int16(Int16Builder),
    Int32(Int32Builder),
    Int64(Int64Builder),
    UInt8(UInt8Builder),
    UInt16(UInt16Builder),
    UInt32(UInt32Builder),
    UInt64(UInt64Builder),
    Float32(Float32Builder),
    Float64(Float64Builder),
    Decimal128(Decimal128Builder),
    Decimal256(Decimal256Builder),
    Utf8(StringBuilder),
    Binary(BinaryBuilder),
    Timestamp(TimestampNanosecondBuilder),
}

impl ColumnBuilder {
    fn new(kind: &FieldKind) -> Result<Self> {
        Ok(match kind {
            FieldKind::Boolean => Self::Boolean(BooleanBuilder::new()),
            FieldKind::Int8 => Self::Int8(Int8Builder::new()),
            FieldKind::Int16 => Self::Int16(Int16Builder::new()),
            FieldKind::Int32 => Self::Int32(Int32Builder::new()),
            FieldKind::Int64 => Self::Int64(Int64Builder::new()),
            FieldKind::UInt8 => Self::UInt8(UInt8Builder::new()),
            FieldKind::UInt16 => Self::UInt16(UInt16Builder::new()),
            FieldKind::UInt32 => Self::UInt32(UInt32Builder::new()),
            FieldKind::UInt64 => Self::UInt64(UInt64Builder::new()),
            FieldKind::Float32 => Self::Float32(Float32Builder::new()),
            FieldKind::Float64 => Self::Float64(Float64Builder::new()),
            FieldKind::Decimal128 { precision, scale } => Self::Decimal128(
                Decimal128Builder::new()
                    .with_precision_and_scale(*precision, *scale)
                    .map_err(|error| {
                        invalid(format!("invalid Decimal128 precision/scale: {error}"))
                    })?,
            ),
            FieldKind::Decimal256 { precision, scale } => Self::Decimal256(
                Decimal256Builder::new()
                    .with_precision_and_scale(*precision, *scale)
                    .map_err(|error| {
                        invalid(format!("invalid Decimal256 precision/scale: {error}"))
                    })?,
            ),
            FieldKind::String | FieldKind::Enum { .. } => Self::Utf8(StringBuilder::new()),
            FieldKind::Binary => Self::Binary(BinaryBuilder::new()),
            FieldKind::TimestampNs => Self::Timestamp(TimestampNanosecondBuilder::new()),
        })
    }

    fn append(&mut self, value: Option<&Scalar>, label: &str) -> Result<()> {
        match value {
            None => {
                self.append_null();
                Ok(())
            }
            Some(scalar) => self.append_scalar(scalar, label),
        }
    }

    fn append_null(&mut self) {
        match self {
            Self::Boolean(builder) => builder.append_null(),
            Self::Int8(builder) => builder.append_null(),
            Self::Int16(builder) => builder.append_null(),
            Self::Int32(builder) => builder.append_null(),
            Self::Int64(builder) => builder.append_null(),
            Self::UInt8(builder) => builder.append_null(),
            Self::UInt16(builder) => builder.append_null(),
            Self::UInt32(builder) => builder.append_null(),
            Self::UInt64(builder) => builder.append_null(),
            Self::Float32(builder) => builder.append_null(),
            Self::Float64(builder) => builder.append_null(),
            Self::Decimal128(builder) => builder.append_null(),
            Self::Decimal256(builder) => builder.append_null(),
            Self::Utf8(builder) => builder.append_null(),
            Self::Binary(builder) => builder.append_null(),
            Self::Timestamp(builder) => builder.append_null(),
        }
    }

    fn append_scalar(&mut self, scalar: &Scalar, label: &str) -> Result<()> {
        let mismatch = |expected: &str| invalid(format!("{label}: expected {expected} value"));
        match (self, scalar) {
            (Self::Boolean(builder), Scalar::Boolean(flag)) => builder.append_value(*flag),
            (Self::Int8(builder), Scalar::Signed(number)) => builder.append_value(
                i8::try_from(*number)
                    .map_err(|_| invalid(format!("{label}: value exceeds int8")))?,
            ),
            (Self::Int16(builder), Scalar::Signed(number)) => builder.append_value(
                i16::try_from(*number)
                    .map_err(|_| invalid(format!("{label}: value exceeds int16")))?,
            ),
            (Self::Int32(builder), Scalar::Signed(number)) => builder.append_value(
                i32::try_from(*number)
                    .map_err(|_| invalid(format!("{label}: value exceeds int32")))?,
            ),
            (Self::Int64(builder), Scalar::Signed(number)) => builder.append_value(
                i64::try_from(*number)
                    .map_err(|_| invalid(format!("{label}: value exceeds int64")))?,
            ),
            (Self::UInt8(builder), Scalar::Unsigned(number)) => builder.append_value(
                u8::try_from(*number)
                    .map_err(|_| invalid(format!("{label}: value exceeds uint8")))?,
            ),
            (Self::UInt16(builder), Scalar::Unsigned(number)) => builder.append_value(
                u16::try_from(*number)
                    .map_err(|_| invalid(format!("{label}: value exceeds uint16")))?,
            ),
            (Self::UInt32(builder), Scalar::Unsigned(number)) => builder.append_value(
                u32::try_from(*number)
                    .map_err(|_| invalid(format!("{label}: value exceeds uint32")))?,
            ),
            (Self::UInt64(builder), Scalar::Unsigned(number)) => builder.append_value(
                u64::try_from(*number)
                    .map_err(|_| invalid(format!("{label}: value exceeds uint64")))?,
            ),
            (Self::Float32(builder), Scalar::Float(number)) => builder.append_value(*number as f32),
            (Self::Float64(builder), Scalar::Float(number)) => builder.append_value(*number),
            (Self::Decimal128(builder), Scalar::Decimal(number)) => {
                builder.append_value(number.to_i128().ok_or_else(|| {
                    invalid(format!("{label}: decimal value exceeds Decimal128 range"))
                })?)
            }
            (Self::Decimal256(builder), Scalar::Decimal(number)) => builder.append_value(*number),
            (Self::Utf8(builder), Scalar::Text(text)) => builder.append_value(text),
            (Self::Binary(builder), Scalar::Binary(bytes)) => builder.append_value(bytes),
            (Self::Timestamp(builder), Scalar::Timestamp(ns)) => builder.append_value(*ns),
            (Self::Boolean(_), _) => return Err(mismatch("boolean")),
            (Self::Int8(_) | Self::Int16(_) | Self::Int32(_) | Self::Int64(_), _) => {
                return Err(mismatch("signed integer"));
            }
            (Self::UInt8(_) | Self::UInt16(_) | Self::UInt32(_) | Self::UInt64(_), _) => {
                return Err(mismatch("unsigned integer"));
            }
            (Self::Float32(_) | Self::Float64(_), _) => return Err(mismatch("floating-point")),
            (Self::Decimal128(_) | Self::Decimal256(_), _) => {
                return Err(mismatch("decimal"));
            }
            (Self::Utf8(_), _) => return Err(mismatch("string")),
            (Self::Binary(_), _) => return Err(mismatch("binary")),
            (Self::Timestamp(_), _) => return Err(mismatch("timestamp")),
        }
        Ok(())
    }

    fn finish(&mut self) -> ArrayRef {
        match self {
            Self::Boolean(builder) => Arc::new(builder.finish()),
            Self::Int8(builder) => Arc::new(builder.finish()),
            Self::Int16(builder) => Arc::new(builder.finish()),
            Self::Int32(builder) => Arc::new(builder.finish()),
            Self::Int64(builder) => Arc::new(builder.finish()),
            Self::UInt8(builder) => Arc::new(builder.finish()),
            Self::UInt16(builder) => Arc::new(builder.finish()),
            Self::UInt32(builder) => Arc::new(builder.finish()),
            Self::UInt64(builder) => Arc::new(builder.finish()),
            Self::Float32(builder) => Arc::new(builder.finish()),
            Self::Float64(builder) => Arc::new(builder.finish()),
            Self::Decimal128(builder) => Arc::new(builder.finish()),
            Self::Decimal256(builder) => Arc::new(builder.finish()),
            Self::Utf8(builder) => Arc::new(builder.finish()),
            Self::Binary(builder) => Arc::new(builder.finish()),
            Self::Timestamp(builder) => Arc::new(builder.finish()),
        }
    }
}

fn scalar_bytes(value: Option<&Scalar>) -> u64 {
    match value {
        None => 0,
        Some(Scalar::Boolean(_)) => 1,
        Some(Scalar::Signed(_) | Scalar::Unsigned(_) | Scalar::Float(_) | Scalar::Timestamp(_)) => {
            8
        }
        Some(Scalar::Decimal(_)) => 32,
        Some(Scalar::Text(text)) => 8 + text.len() as u64,
        Some(Scalar::Binary(bytes)) => 8 + bytes.len() as u64,
    }
}

/// Column builders for one publication schema.
struct BatchBuilder {
    schema: SchemaRef,
    context: StreamContext,
    count: usize,
    estimated_bytes: u64,
    event_timestamp: Int64Builder,
    system_timestamp: Int64Builder,
    exchange: StringBuilder,
    instrument_id: Int64Builder,
    symbol: StringBuilder,
    stream_id: StringBuilder,
    payload: Vec<ColumnBuilder>,
    payload_names: Vec<String>,
}

impl BatchBuilder {
    fn new(schema: &CanonicalSchema, context: &StreamContext) -> Result<Self> {
        let payload: Vec<ColumnBuilder> = schema
            .fields
            .iter()
            .map(|field| ColumnBuilder::new(&field.kind))
            .collect::<Result<_>>()?;
        Ok(Self {
            schema: schema.arrow_schema(),
            context: context.clone(),
            count: 0,
            estimated_bytes: 0,
            event_timestamp: Int64Builder::new(),
            system_timestamp: Int64Builder::new(),
            exchange: StringBuilder::new(),
            instrument_id: Int64Builder::new(),
            symbol: StringBuilder::new(),
            stream_id: StringBuilder::new(),
            payload,
            payload_names: schema
                .fields
                .iter()
                .map(|field| field.definition.name.clone())
                .collect(),
        })
    }

    fn push(&mut self, row: &RowValues) -> Result<()> {
        if row.payload.len() != self.payload.len() {
            return Err(invalid(
                "record payload length disagrees with the compiled schema",
            ));
        }
        self.event_timestamp.append_value(row.event_timestamp_ns);
        match row.system_timestamp_ns {
            Some(timestamp) => self.system_timestamp.append_value(timestamp),
            None => self.system_timestamp.append_null(),
        }
        self.exchange.append_value(&self.context.exchange);
        self.instrument_id.append_value(self.context.instrument_id);
        self.symbol.append_value(&self.context.symbol);
        self.stream_id.append_value(&self.context.stream_id);
        let mut bytes = 8
            + 8
            + 8
            + self.context.exchange.len() as u64
            + self.context.symbol.len() as u64
            + self.context.stream_id.len() as u64;
        for (index, value) in row.payload.iter().enumerate() {
            self.payload[index].append(value.as_ref(), &self.payload_names[index])?;
            bytes += scalar_bytes(value.as_ref());
        }
        self.count += 1;
        self.estimated_bytes = self.estimated_bytes.saturating_add(bytes);
        Ok(())
    }

    fn finish(&mut self) -> Result<Option<RecordBatch>> {
        if self.count == 0 {
            return Ok(None);
        }
        let mut columns: Vec<ArrayRef> = Vec::with_capacity(6 + self.payload.len());
        columns.push(Arc::new(self.event_timestamp.finish()));
        columns.push(Arc::new(self.system_timestamp.finish()));
        columns.push(Arc::new(self.exchange.finish()));
        columns.push(Arc::new(self.instrument_id.finish()));
        columns.push(Arc::new(self.symbol.finish()));
        columns.push(Arc::new(self.stream_id.finish()));
        for builder in &mut self.payload {
            columns.push(builder.finish());
        }
        let batch = RecordBatch::try_new(Arc::clone(&self.schema), columns).map_err(|error| {
            invalid(format!(
                "failed to assemble canonical record batch: {error}"
            ))
        })?;
        self.count = 0;
        self.estimated_bytes = 0;
        Ok(Some(batch))
    }
}

/// Parquet writer for a user-defined canonical schema publication.
pub struct CustomParquetWriter {
    output_root: PathBuf,
    schema: SchemaRef,
    resources: ParquetResourceConfig,
    builder: BatchBuilder,
    writer: Option<ArrowWriter<File>>,
    current_file_rows: u64,
    current_file_start: Option<i64>,
    current_file_end: Option<i64>,
    pending_start: Option<i64>,
    pending_end: Option<i64>,
    current_file_row_groups: u64,
    current_file_bytes: u64,
    next_file_index: u64,
    current_relative: Option<String>,
    files: Vec<WrittenFile>,
    metrics: CustomWriterMetrics,
    finished: bool,
    failed: bool,
}

impl CustomParquetWriter {
    pub fn new(
        output_root: impl AsRef<Path>,
        schema: &CanonicalSchema,
        context: &StreamContext,
        resources: ParquetResourceConfig,
    ) -> Result<Self> {
        if resources.row_group_target_bytes == 0 || resources.file_target_bytes == 0 {
            return Err(invalid(
                "Parquet resource targets must be greater than zero",
            ));
        }
        if resources.file_target_bytes < resources.row_group_target_bytes {
            return Err(invalid(
                "Parquet file target must be at least the row-group target",
            ));
        }
        let output_root = output_root.as_ref().to_path_buf();
        fs::create_dir_all(output_root.join("data")).map_err(|error| {
            invalid(format!(
                "failed to create publication directory {}: {error}",
                output_root.display()
            ))
        })?;
        Ok(Self {
            output_root: output_root.clone(),
            schema: schema.arrow_schema(),
            resources,
            builder: BatchBuilder::new(schema, context)?,
            writer: None,
            current_file_rows: 0,
            current_file_start: None,
            current_file_end: None,
            pending_start: None,
            pending_end: None,
            current_file_row_groups: 0,
            current_file_bytes: 0,
            next_file_index: 0,
            current_relative: None,
            files: Vec::new(),
            metrics: CustomWriterMetrics::default(),
            finished: false,
            failed: false,
        })
    }

    pub fn metrics(&self) -> &CustomWriterMetrics {
        &self.metrics
    }

    pub fn files(&self) -> &[WrittenFile] {
        &self.files
    }

    pub fn write_row(&mut self, row: &RowValues) -> Result<()> {
        if self.finished || self.failed {
            return Err(invalid("Parquet writer is not writable"));
        }
        let timestamp = row.event_timestamp_ns;
        self.builder.push(row)?;
        self.pending_start = Some(self.pending_start.map_or(timestamp, |c| c.min(timestamp)));
        self.pending_end = Some(self.pending_end.map_or(timestamp, |c| c.max(timestamp)));
        self.metrics.start_timestamp_ns = Some(
            self.metrics
                .start_timestamp_ns
                .map_or(timestamp, |c| c.min(timestamp)),
        );
        self.metrics.end_timestamp_ns = Some(
            self.metrics
                .end_timestamp_ns
                .map_or(timestamp, |c| c.max(timestamp)),
        );
        if self.builder.estimated_bytes >= self.resources.row_group_target_bytes
            && let Err(error) = self.flush_batch()
        {
            self.failed = true;
            return Err(error);
        }
        Ok(())
    }

    fn open_file(&mut self) -> Result<()> {
        if self.writer.is_some() {
            return Ok(());
        }
        let relative = format!("data/part-{:06}.parquet", self.next_file_index);
        let path = self.output_root.join(&relative);
        if path.exists() {
            return Err(invalid(format!(
                "publication file already exists: {}",
                path.display()
            )));
        }
        let file = File::create(&path)
            .map_err(|error| invalid(format!("failed to create {}: {error}", path.display())))?;
        let properties = WriterProperties::builder()
            .set_compression(Compression::ZSTD(ZstdLevel::try_new(3).map_err(
                |error| invalid(format!("invalid ZSTD compression level: {error}")),
            )?))
            .build();
        let writer = ArrowWriter::try_new(file, Arc::clone(&self.schema), Some(properties))
            .map_err(|error| invalid(format!("failed to initialize Parquet writer: {error}")))?;
        self.writer = Some(writer);
        self.next_file_index += 1;
        self.current_relative = Some(relative);
        self.current_file_rows = 0;
        self.current_file_row_groups = 0;
        self.current_file_start = None;
        self.current_file_end = None;
        self.current_file_bytes = 0;
        Ok(())
    }

    fn flush_batch(&mut self) -> Result<()> {
        if self.builder.count == 0 {
            return Ok(());
        }
        self.open_file()?;
        if let Some(start) = self.pending_start {
            self.current_file_start = Some(self.current_file_start.map_or(start, |c| c.min(start)));
        }
        if let Some(end) = self.pending_end {
            self.current_file_end = Some(self.current_file_end.map_or(end, |c| c.max(end)));
        }
        self.pending_start = None;
        self.pending_end = None;
        let batch = self.builder.finish()?.expect("nonempty batch");
        let writer = self.writer.as_mut().expect("writer initialized");
        let previous_row_groups = writer.flushed_row_groups().len();
        writer
            .write(&batch)
            .map_err(|error| invalid(format!("failed to write Parquet batch: {error}")))?;
        writer
            .flush()
            .map_err(|error| invalid(format!("failed to flush Parquet row group: {error}")))?;
        let groups = (writer.flushed_row_groups().len() - previous_row_groups) as u64;
        self.current_file_row_groups += groups;
        self.metrics.row_groups_written += groups;
        self.current_file_rows += batch.num_rows() as u64;
        self.metrics.rows_written += batch.num_rows() as u64;
        self.current_file_bytes = writer.bytes_written() as u64;
        if self.current_file_bytes >= self.resources.file_target_bytes {
            self.close_file()?;
        }
        Ok(())
    }

    fn close_file(&mut self) -> Result<()> {
        let Some(writer) = self.writer.take() else {
            return Ok(());
        };
        let metadata = writer
            .close()
            .map_err(|error| invalid(format!("failed to finalize Parquet file: {error}")))?;
        let relative = self.current_relative.take().expect("open file path");
        let path = self.output_root.join(&relative);
        let size_bytes = fs::metadata(&path)
            .map_err(|error| invalid(format!("failed to inspect {}: {error}", path.display())))?
            .len();
        self.files.push(WrittenFile {
            path: relative,
            rows: metadata.file_metadata().num_rows() as u64,
            size_bytes,
            row_groups: self.current_file_row_groups,
            start_timestamp_ns: self.current_file_start,
            end_timestamp_ns: self.current_file_end,
        });
        self.metrics.files_written += 1;
        self.current_file_bytes = 0;
        Ok(())
    }

    pub fn finish(&mut self) -> Result<()> {
        if self.failed {
            return Err(invalid("cannot finalize a failed Parquet writer"));
        }
        if self.finished {
            return Ok(());
        }
        if let Err(error) = self.flush_batch() {
            self.failed = true;
            return Err(error);
        }
        if let Err(error) = self.close_file() {
            self.failed = true;
            return Err(error);
        }
        self.finished = true;
        Ok(())
    }
}

/// Envelope column names are part of the shared physical contract.
pub fn envelope_column_count() -> usize {
    ENVELOPE_COLUMNS.len()
}

/// Arrow data type of a custom field, exposed for validation diagnostics.
pub fn field_data_type(kind: &FieldKind) -> String {
    format!("{}", arrow_data_type(kind))
}
