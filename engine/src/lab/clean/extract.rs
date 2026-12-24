//! Apply the confirmed answers to one record.
use super::{
    answers::{Answers, DataKind, DepthMode, SymbolSource},
    error::{CleanError, Result},
    records::{ColumnKind, Header, Record, path},
    value::{self, Clock},
};
use chrono::TimeZone;
use rust_decimal::Decimal;
use serde_json::Value;

/// Why one row was refused, and the text that caused it.
#[derive(Debug)]
pub struct Bad {
    pub reason: String,
    pub value: String,
}

fn bad(reason: impl Into<String>, value: impl Into<String>) -> Bad {
    Bad {
        reason: reason.into(),
        value: value.into(),
    }
}

#[derive(Debug, Clone)]
pub struct Trade {
    pub symbol: String,
    pub time: i64,
    pub receive: Option<i64>,
    pub price: Decimal,
    pub size: Decimal,
    pub side: &'static str,
    pub id: Option<String>,
}

pub type Levels = Vec<(Decimal, Decimal)>;

#[derive(Debug, Clone)]
pub struct Book {
    pub symbol: String,
    pub time: i64,
    pub receive: Option<i64>,
    pub snapshot: bool,
    pub bids: Levels,
    pub asks: Levels,
}

pub struct Extractor<'a> {
    pub answers: &'a Answers,
    clock: Clock,
    receive: Clock,
    scale: Option<Decimal>,
    /// Numbered level columns found in the current header.
    numbered: Option<Numbered>,
}

#[derive(Default, Clone)]
struct Numbered {
    bids: Vec<(String, String)>,
    asks: Vec<(String, String)>,
}

/// Column names matching `prefix{}suffix`, ordered by the number.
pub fn numbered(header: &Header, pattern: &str) -> Vec<(u32, String)> {
    let Some((prefix, suffix)) = pattern.split_once("{}") else {
        return Vec::new();
    };
    let mut found: Vec<(u32, String)> = header
        .names
        .iter()
        .filter_map(|name| {
            let middle = name.strip_prefix(prefix)?.strip_suffix(suffix)?;
            (!middle.is_empty() && middle.bytes().all(|b| b.is_ascii_digit()))
                .then(|| middle.parse().ok().map(|n| (n, name.clone())))
                .flatten()
        })
        .collect();
    found.sort();
    found
}

pub fn member_symbol(member: Option<&str>) -> String {
    let name = member.unwrap_or_default();
    let name = name.rsplit(['!', '/']).next().unwrap_or(name);
    let stem = name.split('.').next().unwrap_or(name);
    stem.split(['_', '-', ' '])
        .find(|part| {
            !part.is_empty()
                && part.bytes().any(|b| b.is_ascii_alphabetic())
                && !["trades", "trade", "depth", "l2", "data"]
                    .contains(&part.to_ascii_lowercase().as_str())
        })
        .unwrap_or(stem)
        .to_owned()
}

impl<'a> Extractor<'a> {
    pub fn new(answers: &'a Answers) -> Result<Self> {
        let zone =
            value::zone(answers.time_zone.as_deref()).map_err(|e| CleanError::new("answers", e))?;
        let scale = answers
            .price_scale
            .as_deref()
            .map(|s| {
                value::decimal(s, false)
                    .ok()
                    .filter(|d| *d > Decimal::ZERO)
                    .ok_or_else(|| CleanError::new("answers", "The price scale must be positive."))
            })
            .transpose()?;
        Ok(Self {
            answers,
            clock: Clock::new(zone),
            receive: Clock::new(zone),
            scale,
            numbered: None,
        })
    }

    /// Bind the mapped columns to one data file.
    pub fn header(&mut self, header: &Header) -> Result<()> {
        let c = &self.answers.columns;
        self.numbered = None;
        if header.names.is_empty() {
            return Ok(());
        }
        let wanted = [
            ("price", &c.price),
            ("size", &c.size),
            ("side", &c.side),
            ("trade ID", &c.trade_id),
            ("receive time", &c.receive_time),
            ("symbol", &c.symbol),
        ];
        if self.answers.lobster {
            // Each level is ask price, ask size, bid price, bid size.
            let count = header.names.len() / 4;
            if count == 0 || !header.names.len().is_multiple_of(4) {
                return Err(CleanError::new(
                    "columns",
                    "A LOBSTER order book has four columns for each level.",
                ));
            }
            let pair = |offset: usize| {
                (0..count)
                    .map(|i| {
                        (
                            header.names[4 * i + offset].clone(),
                            header.names[4 * i + offset + 1].clone(),
                        )
                    })
                    .collect()
            };
            self.numbered = Some(Numbered {
                bids: pair(2),
                asks: pair(0),
            });
            return Ok(());
        }
        let levels_in_columns = self.answers.data == DataKind::Depth
            && c.bids.is_none()
            && c.bid_price.as_deref().is_some_and(|p| p.contains("{}"));
        for (label, name) in wanted
            .into_iter()
            .filter_map(|(label, name)| name.as_ref().map(|n| (label, n)))
            .chain(c.time.iter().map(|n| ("time", n)))
        {
            if header.position(name).is_none() {
                return Err(CleanError::new(
                    "columns",
                    format!("The {label} column {name:?} is not in the file."),
                ));
            }
        }
        if levels_in_columns {
            let pair = |price: &Option<String>, size: &Option<String>| {
                let prices = numbered(header, price.as_deref().unwrap_or_default());
                let sizes = numbered(header, size.as_deref().unwrap_or_default());
                if prices.is_empty() || prices.len() != sizes.len() {
                    return Err(CleanError::new(
                        "columns",
                        "The price and size columns of the book levels do not match.",
                    ));
                }
                Ok(prices
                    .into_iter()
                    .zip(sizes)
                    .map(|((_, p), (_, s))| (p, s))
                    .collect::<Vec<_>>())
            };
            self.numbered = Some(Numbered {
                bids: pair(&c.bid_price, &c.bid_size)?,
                asks: pair(&c.ask_price, &c.ask_size)?,
            });
        }
        Ok(())
    }

    fn text<'r>(
        record: &'r Record,
        header: &Header,
        name: &str,
    ) -> Option<std::borrow::Cow<'r, str>> {
        record.get(header, name).and_then(value::text)
    }

    fn required<'r>(
        record: &'r Record,
        header: &Header,
        name: &Option<String>,
        label: &str,
    ) -> std::result::Result<std::borrow::Cow<'r, str>, Bad> {
        let name = name
            .as_deref()
            .ok_or_else(|| bad(format!("No {label} column is chosen"), ""))?;
        Self::text(record, header, name).ok_or_else(|| bad(format!("The {label} is empty"), ""))
    }

    fn time(
        clock: &mut Clock,
        answers: &Answers,
        record: &Record,
        header: &Header,
        columns: &[String],
    ) -> std::result::Result<i64, Bad> {
        let mut parts = Vec::with_capacity(columns.len());
        for name in columns {
            parts.push(
                Self::text(record, header, name).ok_or_else(|| bad("The time is empty", ""))?,
            );
        }
        let shown = || parts.join(" ");
        // Typed timestamp columns need no format.
        if let [name] = columns {
            match header.kind(name) {
                ColumnKind::TimestampUtc => {
                    return parts[0]
                        .parse()
                        .map_err(|_| bad("The time is out of range", shown()));
                }
                ColumnKind::TimestampLocal => {
                    let nanos: i64 = parts[0]
                        .parse()
                        .map_err(|_| bad("The time is out of range", shown()))?;
                    let wall = chrono::Utc.timestamp_nanos(nanos).naive_utc();
                    let zone = clock.zone.ok_or_else(|| {
                        bad(
                            "The time has no time zone; choose the time zone of the file",
                            shown(),
                        )
                    })?;
                    return zone
                        .from_local_datetime(&wall)
                        .earliest()
                        .and_then(|t| t.timestamp_nanos_opt())
                        .ok_or_else(|| bad("The time does not exist in this time zone", shown()));
                }
                _ => {}
            }
        }
        let refs: Vec<&str> = parts.iter().map(|p| p.as_ref()).collect();
        clock
            .parse(&refs, answers)
            .map_err(|e| bad(format!("The time {e}"), shown()))
    }

    fn event_time(&mut self, record: &Record, header: &Header) -> std::result::Result<i64, Bad> {
        if self.answers.columns.time.is_empty() {
            return Err(bad("No time column is chosen", ""));
        }
        let time = Self::time(
            &mut self.clock,
            self.answers,
            record,
            header,
            &self.answers.columns.time,
        )?;
        if time <= 0 {
            return Err(bad("The time is not after 1970", time.to_string()));
        }
        Ok(time)
    }

    fn receive_time(
        &mut self,
        record: &Record,
        header: &Header,
    ) -> std::result::Result<Option<i64>, Bad> {
        let Some(name) = &self.answers.columns.receive_time else {
            return Ok(None);
        };
        Self::time(
            &mut self.receive,
            self.answers,
            record,
            header,
            std::slice::from_ref(name),
        )
        .map(Some)
    }

    fn symbol(
        &self,
        record: &Record,
        header: &Header,
        member: Option<&str>,
    ) -> std::result::Result<String, Bad> {
        Ok(match self.answers.symbol_source {
            SymbolSource::Single => String::new(),
            SymbolSource::Member => member_symbol(member),
            SymbolSource::Column => {
                Self::required(record, header, &self.answers.columns.symbol, "symbol")?.into_owned()
            }
        })
    }

    fn selected(&self, symbol: &str) -> bool {
        self.answers.symbols.is_empty() || self.answers.symbols.iter().any(|s| s == symbol)
    }

    fn price(&self, text: &str) -> std::result::Result<Decimal, Bad> {
        let mut price = value::decimal(text, self.answers.decimal_comma)
            .map_err(|e| bad(format!("The price {e}"), text))?;
        if let Some(scale) = self.scale {
            price =
                value::unscale(price, scale).map_err(|e| bad(format!("The price {e}"), text))?;
        }
        if price <= Decimal::ZERO {
            return Err(bad("The price is not greater than zero", text));
        }
        Ok(price)
    }

    fn size(&self, text: &str) -> std::result::Result<Decimal, Bad> {
        value::decimal(text, self.answers.decimal_comma)
            .map_err(|e| bad(format!("The size {e}"), text))
    }

    fn side(&self, code: &str) -> Option<&str> {
        let sides = &self.answers.sides;
        sides
            .get(code)
            .or_else(|| {
                sides
                    .iter()
                    .find(|(k, _)| k.eq_ignore_ascii_case(code))
                    .map(|(_, v)| v)
            })
            .map(String::as_str)
    }

    /// `None` for rows of symbols that were not selected.
    pub fn trade(
        &mut self,
        record: &Record,
        header: &Header,
        member: Option<&str>,
    ) -> std::result::Result<Option<Trade>, Bad> {
        let symbol = self.symbol(record, header, member)?;
        if !self.selected(&symbol) {
            return Ok(None);
        }
        let time = self.event_time(record, header)?;
        let columns = &self.answers.columns;
        let price = self.price(&Self::required(record, header, &columns.price, "price")?)?;
        let size_text = Self::required(record, header, &columns.size, "size")?;
        let size = self.size(&size_text)?;
        if size <= Decimal::ZERO {
            return Err(bad("The size is not greater than zero", size_text));
        }
        let side = match &columns.side {
            None => "unknown",
            Some(name) => match Self::text(record, header, name) {
                // An empty side says nothing; never guess one.
                None => "unknown",
                Some(code) => match self.side(&code) {
                    Some("buy") => "buy",
                    Some("sell") => "sell",
                    Some("unknown") => "unknown",
                    _ => {
                        return Err(bad("This side code has no meaning yet", code));
                    }
                },
            },
        };
        let id = columns
            .trade_id
            .as_ref()
            .and_then(|name| Self::text(record, header, name))
            .map(|s| s.into_owned());
        Ok(Some(Trade {
            symbol,
            time,
            receive: self.receive_time(record, header)?,
            price,
            size,
            side,
            id,
        }))
    }

    fn level(
        &self,
        price: Option<&Value>,
        size: Option<&Value>,
        out: &mut Levels,
        snapshot: bool,
    ) -> std::result::Result<(), Bad> {
        let (Some(price), Some(size)) = (price.and_then(value::text), size.and_then(value::text))
        else {
            return Ok(());
        };
        // LOBSTER fills empty levels with these prices.
        if price == "9999999999" || price == "-9999999999" {
            return Ok(());
        }
        let size = self.size(&size)?;
        if size < Decimal::ZERO {
            return Err(bad("The size is negative", size.to_string()));
        }
        if snapshot && size.is_zero() {
            return Ok(());
        }
        out.push((self.price(&price)?, size));
        Ok(())
    }

    fn array_levels(
        &self,
        record: &Record,
        header: &Header,
        column: &str,
        price: Option<&str>,
        size: Option<&str>,
        snapshot: bool,
    ) -> std::result::Result<Levels, Bad> {
        let owned;
        let list = match record.get(header, column) {
            Some(Value::Array(list)) => list,
            // Text cells may hold the list as JSON.
            Some(Value::String(text)) => {
                owned = serde_json::from_str::<Vec<Value>>(text)
                    .map_err(|_| bad("The list of levels is not valid", text.as_str()))?;
                &owned
            }
            Some(Value::Null) | None => return Ok(Vec::new()),
            Some(other) => return Err(bad("The levels are not a list", other.to_string())),
        };
        let mut out = Vec::with_capacity(list.len());
        for level in list {
            self.level(
                path(level, price.unwrap_or("0")),
                path(level, size.unwrap_or("1")),
                &mut out,
                snapshot,
            )?;
        }
        Ok(out)
    }

    pub fn book(
        &mut self,
        record: &Record,
        header: &Header,
        member: Option<&str>,
        time: Option<i64>,
    ) -> std::result::Result<Option<Book>, Bad> {
        let symbol = self.symbol(record, header, member)?;
        if !self.selected(&symbol) {
            return Ok(None);
        }
        let time = match time {
            Some(time) => time,
            None => self.event_time(record, header)?,
        };
        let c = &self.answers.columns;
        let snapshot = match self.answers.depth_mode {
            DepthMode::Snapshots => true,
            DepthMode::Changes => false,
            DepthMode::ByField => {
                let kind =
                    Self::required(record, header, &self.answers.snapshot_field, "message type")?;
                self.answers.snapshot_value.as_deref() == Some(kind.as_ref())
            }
        };
        let (mut bids, mut asks) = (Vec::new(), Vec::new());
        if let (Some(bid_column), Some(ask_column)) = (&c.bids, &c.asks) {
            // An empty side is a fact; a row with neither side is not a book.
            if record.get(header, bid_column).is_none() && record.get(header, ask_column).is_none()
            {
                return Err(bad("There is no book here", String::new()));
            }
            bids = self.array_levels(
                record,
                header,
                bid_column,
                c.bid_price.as_deref(),
                c.bid_size.as_deref(),
                snapshot,
            )?;
            asks = self.array_levels(
                record,
                header,
                ask_column,
                c.ask_price.as_deref(),
                c.ask_size.as_deref(),
                snapshot,
            )?;
        } else if let Some(numbered) = &self.numbered {
            for (price, size) in &numbered.bids {
                self.level(
                    record.get(header, price),
                    record.get(header, size),
                    &mut bids,
                    snapshot,
                )?;
            }
            for (price, size) in &numbered.asks {
                self.level(
                    record.get(header, price),
                    record.get(header, size),
                    &mut asks,
                    snapshot,
                )?;
            }
        } else {
            let code = Self::required(record, header, &c.side, "side")?;
            let price = self.price(&Self::required(record, header, &c.price, "price")?)?;
            let size = self.size(&Self::required(record, header, &c.size, "size")?)?;
            if size < Decimal::ZERO {
                return Err(bad("The size is negative", size.to_string()));
            }
            match self.side(&code) {
                Some("bid") => bids.push((price, size)),
                Some("ask") => asks.push((price, size)),
                _ => return Err(bad("This side code has no meaning yet", code)),
            }
        }
        Ok(Some(Book {
            symbol,
            time,
            receive: self.receive_time(record, header)?,
            snapshot,
            bids,
            asks,
        }))
    }
}
