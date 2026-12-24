//! Propose what every column means. Each proposal carries its reason and says
//! whether the user has to confirm it; nothing here is applied silently.
use super::{
    answers::{Answers, DataKind, DateOrder, DepthMode, SymbolSource, TimeFormat},
    records::{ColumnKind, path},
    source::Format,
};
use serde::Serialize;
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Debug, Clone, Serialize)]
pub struct Suggestion {
    pub field: &'static str,
    pub value: String,
    pub reason: String,
    pub confirm: bool,
}

#[derive(Debug, Clone, Serialize, Default)]
pub struct MessageKinds {
    pub field: String,
    pub counts: BTreeMap<String, u64>,
}

#[derive(Default)]
pub struct Sample {
    pub format: Option<Format>,
    pub layers: Vec<&'static str>,
    pub member: Option<String>,
    pub names: Vec<String>,
    pub kinds: Vec<ColumnKind>,
    pub rows: Vec<Vec<String>>,
    pub messages: Vec<Value>,
    pub members: Vec<String>,
}

/// Every order with its own ID and an add/cancel/modify action.
pub fn l3_columns(names: &[String]) -> bool {
    let keys: BTreeSet<String> = names.iter().map(|n| key(n)).collect();
    keys.contains("orderid") && (keys.contains("action") || keys.contains("ordertype"))
}

pub fn lobster_member(member: Option<&str>, kind: &str) -> bool {
    member.is_some_and(|m| m.to_ascii_lowercase().contains(&format!("_{kind}_")))
}

fn key(name: &str) -> String {
    name.chars()
        .filter(|c| c.is_alphanumeric())
        .flat_map(char::to_lowercase)
        .collect()
}

const TIME: &[&str] = &[
    "tsevent",
    "hdtsevent",
    "eventtime",
    "exchtime",
    "tradetime",
    "transacttime",
    "participanttimestamp",
    "siptimestamp",
    "timestamp",
    "datetime",
    "time",
    "tsns",
    "timens",
    "ts",
    "createdtime",
    "tradets",
    "exchangetimestamp",
    "t",
    "date",
    "datum",
    "zeit",
    "uhrzeit",
];
const RECEIVE: &[&str] = &[
    "tsrecv",
    "receivetime",
    "recvtime",
    "localtime",
    "localtimestamp",
    "localts",
    "receivets",
];
const PRICE: &[&str] = &[
    "price",
    "px",
    "tradeprice",
    "priceint",
    "lastprice",
    "execprice",
    "kurs",
    "preis",
    "p",
];
const SIZE: &[&str] = &[
    "size",
    "qty",
    "quantity",
    "tradesize",
    "volume",
    "shares",
    "amount",
    "stück",
    "stuck",
    "stueck",
    "vol",
    "sz",
    "q",
    "v",
];
const SIDE: &[&str] = &[
    "side",
    "aggressor",
    "aggressorside",
    "takerside",
    "seite",
    "isbuyermaker",
    "buyorsell",
    "direction",
    "bs",
    "m",
];
const TRADE_ID: &[&str] = &[
    "tradeid",
    "trdmatchid",
    "matchid",
    "execid",
    "id",
    "tid",
    "i",
];
const SYMBOL: &[&str] = &[
    "symbol",
    "ticker",
    "sym",
    "instrumentname",
    "instrument",
    "contract",
    "pair",
    "market",
    "s",
];

fn find<'a>(names: &'a [String], synonyms: &[&str], used: &BTreeSet<&str>) -> Option<&'a String> {
    synonyms
        .iter()
        .find_map(|wanted| {
            names.iter().find(|n| {
                !used.contains(n.as_str())
                    && key(n.trim_start_matches('^')) == *wanted
                    && !n.starts_with('^')
            })
        })
        .or_else(|| {
            synonyms.iter().filter(|s| s.len() > 2).find_map(|wanted| {
                names.iter().find(|n| {
                    !used.contains(n.as_str()) && key(n.trim_start_matches('^')) == *wanted
                })
            })
        })
}

/// A column that only says buy or sell is a side, never a symbol: Bybit names
/// it `S`, which would otherwise read as `s`.
fn says_side(values: &[&str]) -> bool {
    !values.is_empty()
        && values.iter().all(|v| {
            matches!(
                v.to_ascii_lowercase().as_str(),
                "buy" | "sell" | "b" | "s" | "bid" | "ask"
            )
        })
}

fn is_int(s: &str) -> bool {
    let s = s.strip_prefix('-').unwrap_or(s);
    !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit())
}
fn is_decimal(s: &str) -> bool {
    !s.is_empty() && super::value::decimal(s, false).is_ok()
}
fn is_comma_decimal(s: &str) -> bool {
    s.split_once(',')
        .is_some_and(|(a, b)| is_int(&a.replace('.', "")) && is_int(b))
}
fn is_date(s: &str) -> bool {
    [DateOrder::Ymd, DateOrder::Mdy, DateOrder::Dmy]
        .iter()
        .any(|o| super::value::date(s, *o).is_ok())
        && s.contains(['-', '/', '.'])
        && !s.contains(':')
}
fn is_clock(s: &str) -> bool {
    let mut parts = s.split(':');
    parts.next().is_some_and(|h| h.len() <= 2 && is_int(h))
        && parts.next().is_some_and(|m| m.len() == 2 && is_int(m))
}

fn column<'a>(sample: &'a Sample, name: &str) -> Vec<&'a str> {
    let Some(i) = sample.names.iter().position(|n| n == name) else {
        return Vec::new();
    };
    sample
        .rows
        .iter()
        .filter_map(|r| r.get(i))
        .map(String::as_str)
        .filter(|s| !s.is_empty())
        .collect()
}

fn add(
    out: &mut Vec<Suggestion>,
    field: &'static str,
    value: impl Into<String>,
    reason: impl Into<String>,
    confirm: bool,
) {
    out.push(Suggestion {
        field,
        value: value.into(),
        reason: reason.into(),
        confirm,
    });
}

// ------------------------------------------------------------ JSON shape

fn flatten(value: &Value, prefix: &str, depth: u32, out: &mut Vec<(String, String)>) {
    match value {
        Value::Object(map) if depth < 4 => {
            for (name, inner) in map {
                let name = if prefix.is_empty() {
                    name.clone()
                } else {
                    format!("{prefix}.{name}")
                };
                flatten(inner, &name, depth + 1, out);
            }
        }
        // Lists without names become columns 0, 1, 2.
        Value::Array(list) if depth == 0 => {
            for (i, inner) in list.iter().enumerate() {
                flatten(inner, &i.to_string(), depth + 1, out);
            }
        }
        Value::Object(_) | Value::Array(_) => out.push((prefix.to_owned(), value.to_string())),
        Value::Null => out.push((prefix.to_owned(), String::new())),
        Value::String(s) => out.push((prefix.to_owned(), s.clone())),
        other => out.push((prefix.to_owned(), other.to_string())),
    }
}

/// How much a record looks like a trade.
fn trade_score(item: &Value) -> u32 {
    let mut fields = Vec::new();
    flatten(item, "", 0, &mut fields);
    let names: Vec<String> = fields.iter().map(|f| f.0.clone()).collect();
    let none = BTreeSet::new();
    if item.is_array() {
        let numbers = fields.iter().filter(|f| is_decimal(&f.1)).count();
        return if numbers >= 3 { 2 } else { 0 };
    }
    u32::from(find(&names, PRICE, &none).is_some()) * 2
        + u32::from(find(&names, SIZE, &none).is_some()) * 2
        + u32::from(find(&names, TIME, &none).is_some())
}

fn book_keys(item: &Value) -> Option<(&'static str, &'static str)> {
    let map = item.as_object()?;
    [
        ("bids", "asks"),
        ("b", "a"),
        ("buys", "sells"),
        ("levels", "levels"),
    ]
    .into_iter()
    .find(|(b, a)| {
        map.get(*b).is_some_and(Value::is_array) && map.get(*a).is_some_and(Value::is_array)
    })
}

fn array_paths(value: &Value, prefix: &str, depth: u32, out: &mut Vec<String>) {
    if let Value::Object(map) = value {
        for (name, inner) in map {
            let name = if prefix.is_empty() {
                name.clone()
            } else {
                format!("{prefix}.{name}")
            };
            match inner {
                Value::Array(list)
                    if list.first().is_some_and(|i| i.is_object() || i.is_array()) =>
                {
                    out.push(name)
                }
                Value::Object(_) if depth < 3 => array_paths(inner, &name, depth + 1, out),
                _ => {}
            }
        }
    }
}

/// Every place in the messages where records could be, best first.
pub fn record_paths(messages: &[Value], data: DataKind) -> Vec<(String, u32)> {
    let mut candidates = BTreeSet::from([String::new()]);
    for message in messages {
        let mut found = Vec::new();
        array_paths(message, "", 0, &mut found);
        candidates.extend(found);
    }
    let mut scored: Vec<(String, u32)> = candidates
        .into_iter()
        .map(|candidate| {
            let score = messages
                .iter()
                .filter_map(|m| path(m, &candidate))
                .filter_map(|v| match v {
                    Value::Array(list) if !candidate.is_empty() => list.first(),
                    other => Some(other),
                })
                .map(|item| match data {
                    DataKind::Trades if book_keys(item).is_none() => trade_score(item),
                    DataKind::Trades => 0,
                    DataKind::Depth => {
                        u32::from(book_keys(item).is_some()) * 5 + trade_score(item).min(3)
                    }
                })
                .max()
                .unwrap_or(0);
            (candidate, score)
        })
        .collect();
    scored.sort_by(|a, b| b.1.cmp(&a.1).then(a.0.len().cmp(&b.0.len())));
    scored
}

pub fn message_kinds(messages: &[Value]) -> Option<MessageKinds> {
    for field in [
        "topic",
        "channel",
        "arg.channel",
        "e",
        "type",
        "table",
        "event",
        "stream",
        "ch",
    ] {
        let mut counts = BTreeMap::new();
        for message in messages {
            let kind = match path(message, field) {
                Some(Value::String(s)) => s.clone(),
                _ => "(other)".into(),
            };
            *counts.entry(kind).or_insert(0) += 1;
        }
        if counts.len() > 1 && counts.len() <= 40
            || counts.len() == 1 && !counts.contains_key("(other)")
        {
            return Some(MessageKinds {
                field: field.into(),
                counts,
            });
        }
    }
    None
}

/// Turn JSON messages into a table for the column suggestions.
pub fn tabulate(sample: &mut Sample, answers: &Answers) {
    let records = answers.records_path.clone().unwrap_or_default();
    let mut items = Vec::new();
    for message in &sample.messages {
        let keep = match (&answers.message_field, &answers.message_value) {
            (Some(field), Some(wanted)) => match path(message, field) {
                Some(Value::String(s)) => s == wanted,
                _ => false,
            },
            _ => true,
        };
        if !keep {
            continue;
        }
        match path(message, &records) {
            Some(Value::Array(list)) if !records.is_empty() => {
                items.extend(list.iter().map(|i| (i, Some(message))))
            }
            Some(item) => items.push((item, None)),
            None => {}
        }
        if items.len() >= 500 {
            break;
        }
    }
    let mut names: Vec<String> = Vec::new();
    let mut tables = Vec::new();
    for (item, message) in items {
        let mut fields = Vec::new();
        flatten(item, "", 0, &mut fields);
        if let Some(Value::Object(outer)) = message {
            for (name, value) in outer {
                if !value.is_object() && !value.is_array() {
                    let mut scalar = Vec::new();
                    flatten(value, &format!("^{name}"), 1, &mut scalar);
                    fields.extend(scalar);
                }
            }
        }
        for (name, _) in &fields {
            if !names.contains(name) {
                names.push(name.clone());
            }
        }
        tables.push(fields.into_iter().collect::<BTreeMap<_, _>>());
    }
    sample.rows = tables
        .into_iter()
        .map(|t| {
            names
                .iter()
                .map(|n| t.get(n).cloned().unwrap_or_default())
                .collect()
        })
        .collect();
    sample.kinds = vec![ColumnKind::Text; names.len()];
    sample.names = names;
}

// ------------------------------------------------------------ columns

fn epoch_format(values: &[&str]) -> Option<(TimeFormat, &'static str)> {
    let first = values.first()?;
    let whole = first.split('.').next()?;
    if !is_int(whole) {
        return None;
    }
    Some(match whole.len() {
        9 | 10 => (TimeFormat::EpochSeconds, "seconds"),
        12 | 13 => (TimeFormat::EpochMilliseconds, "milliseconds"),
        15 | 16 => (TimeFormat::EpochMicroseconds, "microseconds"),
        18 | 19 => (TimeFormat::EpochNanoseconds, "nanoseconds"),
        _ => return None,
    })
}

fn date_order(values: &[&str]) -> (DateOrder, bool, &'static str) {
    let parts: Vec<Vec<u32>> = values
        .iter()
        .map(|v| {
            v.split([' ', 'T'])
                .next()
                .unwrap_or_default()
                .split(['-', '/', '.'])
                .filter_map(|p| p.parse().ok())
                .collect()
        })
        .filter(|p: &Vec<u32>| p.len() == 3)
        .collect();
    if parts.first().is_none_or(|p| p[0] > 31) {
        return (DateOrder::Ymd, false, "The year comes first.");
    }
    if parts.iter().any(|p| p[0] > 12) {
        return (
            DateOrder::Dmy,
            false,
            "The first number is larger than 12, so it is the day.",
        );
    }
    if parts.iter().any(|p| p[1] > 12) {
        return (
            DateOrder::Mdy,
            false,
            "The second number is larger than 12, so it is the day.",
        );
    }
    if values.first().is_some_and(|v| v.contains('.')) {
        (
            DateOrder::Dmy,
            true,
            "Dates with dots usually start with the day.",
        )
    } else {
        (
            DateOrder::Mdy,
            true,
            "Dates with slashes usually start with the month.",
        )
    }
}

fn suggest_time(sample: &Sample, answers: &mut Answers, german: bool, out: &mut Vec<Suggestion>) {
    let used = BTreeSet::new();
    let mut date_column = None;
    let mut clock_column = None;
    for (i, name) in sample.names.iter().enumerate() {
        let values = column(sample, name);
        let Some(first) = values.first() else {
            continue;
        };
        if date_column.is_none() && is_date(first) && i < 4 {
            date_column = Some(name.clone());
        } else if clock_column.is_none() && is_clock(first) && !first.contains(['-', '/']) && i < 4
        {
            clock_column = Some(name.clone());
        }
    }
    let time = if let (Some(date), Some(clock)) = (&date_column, &clock_column) {
        vec![date.clone(), clock.clone()]
    } else {
        let named = find(&sample.names, TIME, &used).cloned();
        let guessed = named.or_else(|| {
            sample
                .names
                .iter()
                .find(|n| {
                    let values = column(sample, n);
                    epoch_format(&values).is_some()
                        || values
                            .first()
                            .is_some_and(|v| v.len() > 18 && v.as_bytes().get(4) == Some(&b'-'))
                })
                .cloned()
        });
        guessed.into_iter().collect()
    };
    if time.is_empty() {
        return;
    }
    add(
        out,
        "time",
        time.join(" + "),
        "These columns hold dates and times.",
        false,
    );
    answers.columns.time = time;
    let first_column = answers.columns.time[0].clone();
    let kind = sample
        .names
        .iter()
        .position(|n| n == &first_column)
        .and_then(|i| sample.kinds.get(i).copied())
        .unwrap_or(ColumnKind::Text);
    let values = column(sample, &first_column);
    let mut needs_zone = kind == ColumnKind::TimestampLocal;
    if matches!(kind, ColumnKind::TimestampUtc | ColumnKind::TimestampLocal) {
    } else if answers.columns.time.len() == 2 {
        answers.time_format = TimeFormat::DateTime;
        needs_zone = true;
    } else if let Some((format, unit)) = epoch_format(&values) {
        answers.time_format = format;
        add(
            out,
            "time_unit",
            unit,
            format!("The numbers have the size of {unit} since 1970."),
            false,
        );
    } else if let Some(first) = values.first() {
        let iso = first.len() >= 19
            && first.as_bytes().get(4) == Some(&b'-')
            && matches!(first.as_bytes().get(10), Some(b'T' | b' '));
        if iso {
            answers.time_format = TimeFormat::Iso;
            needs_zone = !(first.ends_with('Z') || first[19..].contains(['+', '-']));
        } else if first.contains(':') {
            answers.time_format = TimeFormat::DateTime;
            needs_zone = true;
        } else if first
            .parse::<f64>()
            .is_ok_and(|v| (20_000.0..80_000.0).contains(&v))
        {
            answers.time_format = TimeFormat::Excel;
            add(
                out,
                "time_unit",
                "spreadsheet days",
                "These look like spreadsheet date numbers.",
                true,
            );
            needs_zone = true;
        }
    }
    if answers.time_format == TimeFormat::DateTime {
        let dates = column(sample, &first_column);
        let (order, confirm, reason) = date_order(&dates);
        answers.date_order = order;
        add(
            out,
            "date_order",
            format!("{order:?}").to_lowercase(),
            reason,
            confirm,
        );
    }
    if needs_zone {
        let (zone, reason) = if german {
            ("Europe/Berlin", "The column names are German.")
        } else if answers.date_order == DateOrder::Mdy
            && answers.time_format == TimeFormat::DateTime
        {
            (
                "America/New_York",
                "Month-first dates are usually from a US provider.",
            )
        } else {
            ("UTC", "The file does not say its time zone.")
        };
        answers.time_zone = Some(zone.into());
        add(out, "time_zone", zone, reason, true);
    }
}

fn side_codes(
    sample: &Sample,
    name: &str,
    databento: bool,
    answers: &mut Answers,
    out: &mut Vec<Suggestion>,
) {
    let codes: BTreeSet<&str> = column(sample, name).into_iter().take(500).collect();
    if codes.len() > 8 {
        return;
    }
    let column_key = key(name);
    let german = column_key == "seite";
    let mut confirm = false;
    for code in &codes {
        let lower = code.to_ascii_lowercase();
        let meaning = if databento {
            confirm = true;
            match lower.as_str() {
                "b" => Some("buy"),
                "a" => Some("sell"),
                "n" => Some("unknown"),
                _ => None,
            }
        } else if column_key == "isbuyermaker" || column_key == "m" {
            confirm = true;
            match lower.as_str() {
                "true" | "1" => Some("sell"),
                "false" | "0" => Some("buy"),
                _ => None,
            }
        } else {
            match lower.as_str() {
                "buy" | "buyer" => Some("buy"),
                "sell" | "seller" => Some("sell"),
                "unknown" | "none" | "n" => Some("unknown"),
                "k" if german => Some("buy"),
                "v" if german => Some("sell"),
                "b" | "bid" | "1" | "+1" => Some("buy"),
                "s" | "a" | "ask" | "2" | "-1" => Some("sell"),
                _ => None,
            }
            .inspect(|_| confirm |= !matches!(lower.as_str(), "buy" | "sell" | "unknown"))
        };
        if let Some(meaning) = meaning {
            answers.sides.insert((*code).to_owned(), meaning.to_owned());
        }
    }
    let shown = codes
        .iter()
        .map(|c| {
            format!(
                "{c} = {}",
                answers.sides.get(*c).map_or("?", String::as_str)
            )
        })
        .collect::<Vec<_>>()
        .join(", ");
    let reason = if databento {
        "Databento marks who started the trade: B is the buyer, A is the seller."
    } else if german {
        "K is Kauf (buy) and V is Verkauf (sell)."
    } else {
        "Who started the trade, from the codes in this column."
    };
    add(
        out,
        "sides",
        shown,
        reason,
        confirm || answers.sides.len() < codes.len(),
    );
}

fn book_sides(sample: &Sample, name: &str, answers: &mut Answers) {
    for code in column(sample, name).into_iter().collect::<BTreeSet<_>>() {
        let meaning = match code.to_ascii_lowercase().as_str() {
            "bid" | "buy" | "b" | "1" => "bid",
            "ask" | "sell" | "a" | "s" | "offer" | "-1" | "2" => "ask",
            _ => continue,
        };
        answers.sides.insert(code.to_owned(), meaning.into());
    }
}

/// Fill in answers from the sample and explain each choice.
pub fn suggest(
    sample: &mut Sample,
    data: Option<DataKind>,
    hint: Option<&Answers>,
) -> (Answers, Vec<Suggestion>) {
    let mut answers = Answers::default();
    let mut out = Vec::new();
    let is_json = sample.format == Some(Format::Json);
    let placed = hint.filter(|h| h.records_path.is_some() || h.message_value.is_some());
    if is_json && let Some(chosen) = placed {
        // The user already said where the records are; only name the columns.
        answers.records_path = chosen.records_path.clone();
        answers.message_field = chosen.message_field.clone();
        answers.message_value = chosen.message_value.clone();
        tabulate(sample, &answers);
    } else if is_json {
        let guess = data.unwrap_or_else(|| {
            // A recording with trades and books is read as trades unless asked.
            let trades = message_kinds(&sample.messages).is_some_and(|k| {
                k.counts
                    .keys()
                    .any(|name| name.to_ascii_lowercase().contains("trade"))
            });
            if !trades && sample.messages.iter().any(|m| book_keys(m).is_some()) {
                DataKind::Depth
            } else {
                DataKind::Trades
            }
        });
        let paths = record_paths(&sample.messages, guess);
        if let Some((best, _)) = paths.first().filter(|p| p.1 > 0)
            && !best.is_empty()
        {
            answers.records_path = Some(best.clone());
            add(
                &mut out,
                "records_path",
                best.clone(),
                "The records are inside this list.",
                true,
            );
        }
        // Keep only the messages that carry the chosen records.
        if let Some(kinds) = message_kinds(&sample.messages).filter(|k| k.counts.len() > 1) {
            let records = answers.records_path.clone().unwrap_or_default();
            let score = |wanted: &str| {
                sample
                    .messages
                    .iter()
                    .filter(|m| path(m, &kinds.field).and_then(Value::as_str) == Some(wanted))
                    .filter_map(|m| match path(m, &records) {
                        Some(Value::Array(l)) if !records.is_empty() => l.first(),
                        other => other,
                    })
                    .map(|item| match guess {
                        DataKind::Trades => trade_score(item),
                        DataKind::Depth => u32::from(book_keys(item).is_some()) * 5,
                    })
                    .max()
                    .unwrap_or(0)
            };
            let preferred = kinds
                .counts
                .keys()
                .map(|k| {
                    let lower = k.to_ascii_lowercase();
                    let named = match guess {
                        DataKind::Trades => lower.contains("trade"),
                        DataKind::Depth => {
                            ["book", "depth", "l2"].iter().any(|w| lower.contains(w))
                        }
                    };
                    (score(k) + u32::from(named) * 10, k.clone())
                })
                .max()
                .filter(|(s, _)| *s >= 4);
            if let Some((_, value)) = preferred {
                add(
                    &mut out,
                    "message_value",
                    value.clone(),
                    format!("These messages hold the data ({} = {value}).", kinds.field),
                    true,
                );
                answers.message_field = Some(kinds.field.clone());
                answers.message_value = Some(value);
            }
        }
        tabulate(sample, &answers);
    }
    let names = sample.names.clone();
    let keys: BTreeSet<String> = names.iter().map(|n| key(n)).collect();
    let databento = (keys.contains("publisherid") || keys.contains("hdpublisherid"))
        && (keys.contains("instrumentid") || keys.contains("hdinstrumentid"));
    let german = keys.contains("kurs") || keys.contains("datum") || keys.contains("zeit");
    let indexed = names.iter().any(|n| n.starts_with("bid_px_"));
    let lobster = sample
        .members
        .iter()
        .any(|m| lobster_member(Some(m), "orderbook"));
    // Only the chosen kind of message says what this data is.
    let chosen: Vec<&Value> = sample
        .messages
        .iter()
        .filter(|m| match (&answers.message_field, &answers.message_value) {
            (Some(field), Some(value)) => {
                path(m, field).and_then(Value::as_str) == Some(value.as_str())
            }
            _ => true,
        })
        .collect();
    let book_message = is_json
        && chosen.iter().take(50).any(|m| {
            book_keys(path(m, answers.records_path.as_deref().unwrap_or_default()).unwrap_or(m))
                .is_some()
        });
    let detected = if indexed || lobster || book_message {
        DataKind::Depth
    } else {
        let side = find(&names, SIDE, &BTreeSet::new());
        let bid_ask = side.is_some_and(|s| {
            let codes: BTreeSet<String> = column(sample, s)
                .iter()
                .map(|c| c.to_ascii_lowercase())
                .collect();
            codes.contains("bid") && codes.contains("ask")
        });
        if bid_ask {
            DataKind::Depth
        } else {
            DataKind::Trades
        }
    };
    answers.data = data.unwrap_or(detected);

    if lobster && answers.data == DataKind::Depth {
        answers.lobster = true;
        answers.header = Some(false);
        answers.time_format = TimeFormat::SecondsAfterMidnight;
        answers.time_zone = Some("America/New_York".into());
        answers.price_scale = Some("10000".into());
        answers.columns.time = vec!["column_1".into()];
        let member = sample
            .members
            .iter()
            .find(|m| lobster_member(Some(m), "orderbook"))
            .cloned()
            .unwrap_or_default();
        let name = member
            .rsplit(['!', '/'])
            .next()
            .unwrap_or(&member)
            .to_owned();
        answers.date = name.split('_').nth(1).map(str::to_owned);
        add(
            &mut out,
            "layout",
            "LOBSTER order book",
            "Times come from the message file, levels from the order book file.",
            true,
        );
        add(
            &mut out,
            "price_scale",
            "10000",
            "LOBSTER stores prices times 10,000.",
            true,
        );
        add(
            &mut out,
            "time_zone",
            "America/New_York",
            "LOBSTER times are New York time.",
            true,
        );
        if let Some(date) = &answers.date {
            add(&mut out, "date", date.clone(), "From the file name.", true);
        }
        return (answers, out);
    }

    suggest_time(sample, &mut answers, german, &mut out);
    let mut used: BTreeSet<String> = answers.columns.time.iter().cloned().collect();
    let pick = |synonyms: &[&str], used: &mut BTreeSet<String>| {
        let borrowed: BTreeSet<&str> = used.iter().map(String::as_str).collect();
        let found = find(&names, synonyms, &borrowed).cloned();
        if let Some(found) = &found {
            used.insert(found.clone());
        }
        found
    };
    answers.columns.receive_time = pick(RECEIVE, &mut used);
    let sides: Vec<String> = names
        .iter()
        .filter(|n| !used.contains(*n) && says_side(&column(sample, n)))
        .cloned()
        .collect();
    used.extend(sides.iter().cloned());
    let symbol = pick(SYMBOL, &mut used).filter(|s| {
        column(sample, s)
            .first()
            .is_some_and(|v| v.bytes().any(|b| b.is_ascii_alphabetic()))
    });
    for side in &sides {
        used.remove(side);
    }
    if let Some(symbol) = symbol {
        add(
            &mut out,
            "symbol",
            symbol.clone(),
            "This column names the instrument.",
            false,
        );
        answers.columns.symbol = Some(symbol);
        answers.symbol_source = SymbolSource::Column;
    } else if sample.members.len() > 1 {
        let symbols: BTreeSet<String> = sample
            .members
            .iter()
            .map(|m| super::extract::member_symbol(Some(m)))
            .collect();
        if symbols.len() == sample.members.len() {
            answers.symbol_source = SymbolSource::Member;
            add(
                &mut out,
                "symbol",
                "file names",
                "Each file in the archive is one instrument.",
                true,
            );
        }
    }

    match answers.data {
        DataKind::Trades => {
            answers.columns.price = pick(PRICE, &mut used);
            answers.columns.size = pick(SIZE, &mut used);
            answers.columns.side = pick(SIDE, &mut used).or_else(|| sides.first().cloned());
            used.extend(answers.columns.side.clone());
            answers.columns.trade_id = pick(TRADE_ID, &mut used);
            // Without names, go by the shape of the values.
            if answers.columns.price.is_none() {
                answers.columns.price = names
                    .iter()
                    .find(|n| {
                        !used.contains(*n)
                            && column(sample, n)
                                .iter()
                                .take(20)
                                .all(|v| (is_decimal(v) && v.contains('.')) || is_comma_decimal(v))
                            && !column(sample, n).is_empty()
                    })
                    .cloned();
                if let Some(found) = &answers.columns.price {
                    used.insert(found.clone());
                    add(
                        &mut out,
                        "price",
                        found.clone(),
                        "The first column of decimal numbers.",
                        true,
                    );
                }
            }
            if answers.columns.size.is_none() {
                answers.columns.size = names
                    .iter()
                    .rev()
                    .find(|n| {
                        let values = column(sample, n);
                        !used.contains(*n)
                            && !values.is_empty()
                            && values.iter().take(50).all(|v| is_int(v))
                    })
                    .cloned();
                if let Some(found) = &answers.columns.size {
                    used.insert(found.clone());
                    add(
                        &mut out,
                        "size",
                        found.clone(),
                        "A column of whole numbers.",
                        true,
                    );
                }
            }
            if let Some(side) = answers.columns.side.clone() {
                side_codes(sample, &side, databento, &mut answers, &mut out);
            } else {
                add(
                    &mut out,
                    "side",
                    "unknown",
                    "There is no side column, so the side stays unknown.",
                    false,
                );
            }
        }
        DataKind::Depth => {
            if indexed {
                for (field, pattern) in [
                    (&mut answers.columns.bid_price, "bid_px_{}"),
                    (&mut answers.columns.bid_size, "bid_sz_{}"),
                    (&mut answers.columns.ask_price, "ask_px_{}"),
                    (&mut answers.columns.ask_size, "ask_sz_{}"),
                ] {
                    *field = Some(pattern.into());
                }
                answers.depth_mode = DepthMode::Snapshots;
                add(
                    &mut out,
                    "depth_mode",
                    "snapshots",
                    "Every row has the best levels of the book.",
                    false,
                );
            } else if let Some((bids, asks)) = chosen.iter().find_map(|m| {
                book_keys(path(m, answers.records_path.as_deref().unwrap_or_default()).unwrap_or(m))
            }) {
                answers.columns.bids = Some(bids.into());
                answers.columns.asks = Some(asks.into());
                if bids == "levels" {
                    answers.columns.bid_price = Some("bid_px".into());
                    answers.columns.bid_size = Some("bid_sz".into());
                    answers.columns.ask_price = Some("ask_px".into());
                    answers.columns.ask_size = Some("ask_sz".into());
                }
                let typed = sample
                    .names
                    .iter()
                    .find(|n| matches!(key(n.trim_start_matches('^')).as_str(), "type" | "action"))
                    .filter(|n| column(sample, n).contains(&"snapshot"));
                if let Some(field) = typed {
                    answers.depth_mode = DepthMode::ByField;
                    answers.snapshot_field = Some(field.clone());
                    answers.snapshot_value = Some("snapshot".into());
                    add(
                        &mut out,
                        "depth_mode",
                        "by message type",
                        "Messages say whether they are snapshots.",
                        true,
                    );
                } else {
                    add(
                        &mut out,
                        "depth_mode",
                        "snapshots",
                        "Each message looks like the whole visible book.",
                        true,
                    );
                }
            } else {
                answers.columns.price = pick(PRICE, &mut used);
                answers.columns.size = pick(SIZE, &mut used);
                answers.columns.side = pick(SIDE, &mut used);
                if let Some(side) = answers.columns.side.clone() {
                    book_sides(sample, &side, &mut answers);
                }
                answers.depth_mode = DepthMode::Changes;
                add(
                    &mut out,
                    "depth_mode",
                    "changes",
                    "Each row changes one price of the book.",
                    true,
                );
            }
        }
    }
    for (label, field, value) in [
        ("price", "price", &answers.columns.price),
        ("size", "size", &answers.columns.size),
        ("trade ID", "trade_id", &answers.columns.trade_id),
    ] {
        if let Some(value) = value
            && !out.iter().any(|s| s.field == field)
        {
            add(
                &mut out,
                field,
                value.clone(),
                format!("The column name says it is the {label}."),
                false,
            );
        }
    }
    // Decimal commas and multiplied prices.
    let price_column = answers
        .columns
        .price
        .clone()
        .or_else(|| indexed.then(|| "bid_px_00".to_owned()));
    if let Some(price) = price_column {
        let values = column(sample, &price);
        if !values.is_empty() && values.iter().take(200).any(|v| is_comma_decimal(v)) {
            answers.decimal_comma = true;
            add(
                &mut out,
                "decimal_comma",
                "true",
                format!("{} uses a comma for decimals.", values[0]),
                true,
            );
        } else if !values.is_empty()
            && values
                .iter()
                .take(200)
                .all(|v| is_int(v) && (databento || v.len() >= 10))
        {
            answers.price_scale = Some("1000000000".into());
            add(
                &mut out,
                "price_scale",
                "1000000000",
                if databento {
                    "Databento stores prices times 1,000,000,000.".to_owned()
                } else {
                    format!("Prices like {} are probably multiplied.", values[0])
                },
                true,
            );
        }
    }
    if let Some(price) = &answers.columns.price {
        let floating = sample
            .names
            .iter()
            .position(|n| n == price)
            .and_then(|i| sample.kinds.get(i))
            == Some(&ColumnKind::Float);
        if floating {
            add(
                &mut out,
                "price",
                price.clone(),
                "The file stores prices as floating point numbers. They are read with the digits the file holds.",
                true,
            );
        }
    }
    (answers, out)
}
