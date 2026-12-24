//! What the user confirmed. Stored as TOML beside each import and replayed when
//! the same layout appears again.
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DataKind {
    #[default]
    Trades,
    Depth,
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TimeFormat {
    EpochSeconds,
    EpochMilliseconds,
    EpochMicroseconds,
    #[default]
    EpochNanoseconds,
    /// `2024-03-05T14:30:00.5Z`, with or without an offset.
    Iso,
    /// A date and a clock time in one or two columns.
    DateTime,
    /// LOBSTER: seconds after local midnight of `date`.
    SecondsAfterMidnight,
    /// Spreadsheet serial day numbers.
    Excel,
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DateOrder {
    #[default]
    Ymd,
    Mdy,
    Dmy,
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SymbolSource {
    /// The whole file is one instrument.
    #[default]
    Single,
    Column,
    /// One instrument per file inside an archive, named after the file.
    Member,
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DepthMode {
    /// Every row or message is the whole visible book.
    #[default]
    Snapshots,
    /// New size at one price; size zero removes the price.
    Changes,
    /// `snapshot_field` says which of the two each message is.
    ByField,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Columns {
    /// One column, or a date column followed by a time column.
    pub time: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub receive_time: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub price: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub size: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub side: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub trade_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub symbol: Option<String>,
    /// Depth: arrays of levels.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub bids: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub asks: Option<String>,
    /// Depth: field inside one level, or a column pattern such as `bid_px_{}`
    /// when levels are numbered columns.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub bid_price: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub bid_size: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub ask_price: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub ask_size: Option<String>,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Answers {
    pub data: DataKind,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub delimiter: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub header: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub records_path: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub message_field: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub message_value: Option<String>,
    pub columns: Columns,
    pub time_format: TimeFormat,
    pub date_order: DateOrder,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub date: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub time_zone: Option<String>,
    pub decimal_comma: bool,
    /// Prices in the file are this many times the real price.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub price_scale: Option<String>,
    /// Source code to `buy`, `sell`, `unknown`, or for depth `bid`, `ask`.
    #[serde(skip_serializing_if = "BTreeMap::is_empty")]
    pub sides: BTreeMap<String, String>,
    pub symbol_source: SymbolSource,
    /// Selected symbols; empty keeps every symbol.
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub symbols: Vec<String>,
    pub depth_mode: DepthMode,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub snapshot_field: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub snapshot_value: Option<String>,
    pub skip_bad_rows: bool,
    /// Exchange time zone of a market that closes; overnight gaps are expected.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub session_zone: Option<String>,
    /// Read only the LOBSTER order book and take times from the message file.
    pub lobster: bool,
}
