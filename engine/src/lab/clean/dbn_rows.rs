//! Databento Binary Encoding. Prices are fixed point integers, so they stay exact.
use super::{
    error::{CleanError, Result},
    records::{Body, ColumnKind, Header, Record, Shape, Sink},
    source::Flow,
};
use dbn::{
    Schema, UNDEF_PRICE, UNDEF_TIMESTAMP,
    decode::{DbnMetadata, DecodeRecordRef},
};
use serde_json::Value;
use std::io::{BufReader, Read};

fn bad(error: impl std::fmt::Display) -> CleanError {
    let text = error.to_string();
    CleanError::new(
        "damaged",
        format!("The DBN file is cut off or damaged: {text}"),
    )
}

/// A price stored in units of one billionth.
fn price(value: i64) -> Value {
    if value == UNDEF_PRICE {
        return Value::Null;
    }
    Value::String(
        rust_decimal::Decimal::from_i128_with_scale(i128::from(value), 9)
            .normalize()
            .to_string(),
    )
}

fn time(value: u64) -> Value {
    if value == UNDEF_TIMESTAMP {
        Value::Null
    } else {
        Value::from(value)
    }
}

pub fn rows(reader: &mut dyn Read, sink: &mut dyn Sink) -> Result<(Flow, Shape)> {
    let mut decoder = dbn::decode::dbn::Decoder::new(BufReader::new(reader)).map_err(bad)?;
    let metadata = decoder.metadata().clone();
    let schema = metadata.schema;
    if matches!(schema, Some(Schema::Mbo)) {
        return Err(CleanError::l3());
    }
    let depth = matches!(schema, Some(Schema::Mbp10));
    if !depth && !matches!(schema, Some(Schema::Trades)) {
        return Err(CleanError::new(
            "unsupported",
            format!(
                "This DBN file has {} records. FinThesis supports trades and L2 depth (mbp-10).",
                schema.map_or_else(|| "mixed".to_owned(), |s| s.to_string())
            ),
        ));
    }
    let symbols = metadata.symbol_map().ok();
    let mut names: Vec<String> = [
        "ts_event", "ts_recv", "price", "size", "side", "symbol", "sequence",
    ]
    .map(String::from)
    .into();
    if depth {
        for level in 0..10 {
            for field in ["bid_px", "ask_px", "bid_sz", "ask_sz"] {
                names.push(format!("{field}_{level:02}"));
            }
        }
    }
    let kinds = names
        .iter()
        .map(|n| {
            if n.starts_with("ts_") {
                ColumnKind::TimestampUtc
            } else {
                ColumnKind::Text
            }
        })
        .collect();
    let header = Header::new(names, kinds);
    sink.header(&header)?;
    let symbol = |ts: u64, instrument: u32| {
        Value::String(
            symbols
                .as_ref()
                .and_then(|map| map.get_for_ts(ts, instrument.into()))
                .cloned()
                .unwrap_or_else(|| instrument.to_string()),
        )
    };
    let side = |c: std::ffi::c_char| Value::String((c as u8 as char).to_string());
    let mut line = 0u64;
    while let Some(record) = decoder.decode_record_ref().map_err(bad)? {
        line += 1;
        let cells = if let Some(trade) = record.get::<dbn::TradeMsg>() {
            vec![
                time(trade.hd.ts_event),
                time(trade.ts_recv),
                price(trade.price),
                Value::from(trade.size),
                side(trade.side),
                symbol(trade.ts_recv, trade.hd.instrument_id),
                Value::from(trade.sequence),
            ]
        } else if let Some(book) = record.get::<dbn::Mbp10Msg>() {
            let mut cells = vec![
                time(book.hd.ts_event),
                time(book.ts_recv),
                price(book.price),
                Value::from(book.size),
                side(book.side),
                symbol(book.ts_recv, book.hd.instrument_id),
                Value::from(book.sequence),
            ];
            for level in &book.levels {
                cells.extend([
                    price(level.bid_px),
                    price(level.ask_px),
                    Value::from(level.bid_sz),
                    Value::from(level.ask_sz),
                ]);
            }
            cells
        } else {
            continue;
        };
        let flow = sink.record(
            &header,
            Record {
                line,
                body: Body::Row(cells),
            },
        )?;
        if flow == Flow::Stop {
            return Ok((Flow::Stop, Shape::default()));
        }
    }
    Ok((Flow::Continue, Shape::default()))
}
