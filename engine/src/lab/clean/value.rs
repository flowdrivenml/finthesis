//! Exact decimals and nanosecond times. Nothing here passes through binary
//! floating point.
use super::answers::{Answers, DateOrder, TimeFormat};
use chrono::{NaiveDate, NaiveDateTime, TimeZone};
use chrono_tz::Tz;
use rust_decimal::Decimal;
use serde_json::Value;

pub type Parsed<T> = std::result::Result<T, String>;

pub fn text(value: &Value) -> Option<std::borrow::Cow<'_, str>> {
    match value {
        Value::Null => None,
        Value::String(s) => Some(s.trim().into()),
        Value::Bool(b) => Some(if *b { "true".into() } else { "false".into() }),
        Value::Number(n) => Some(n.to_string().into()),
        _ => None,
    }
    .filter(|s: &std::borrow::Cow<'_, str>| !s.is_empty())
}

pub fn decimal(source: &str, comma: bool) -> Parsed<Decimal> {
    let mut owned;
    let mut s = source.trim();
    if comma {
        // `1.234,5` groups thousands with dots; a dot alone is not accepted.
        if s.contains('.') && !s.contains(',') {
            return Err("is not a number with a decimal comma".into());
        }
        owned = s.replace('.', "");
        owned = owned.replacen(',', ".", 1);
        s = &owned;
    }
    let parsed = if s.contains(['e', 'E']) {
        Decimal::from_scientific(s)
    } else {
        Decimal::from_str_exact(s)
    };
    parsed.map_err(|_| "is not an exact number".into())
}

/// Divide by the stored multiplier, refusing any rounding.
pub fn unscale(value: Decimal, scale: Decimal) -> Parsed<Decimal> {
    let result = value
        .checked_div(scale)
        .ok_or("cannot be divided by the price scale")?;
    if result.checked_mul(scale) != Some(value) {
        return Err("cannot be divided exactly by the price scale".into());
    }
    Ok(result)
}

const NANOS: i64 = 1_000_000_000;

fn epoch(source: &str, unit: i64) -> Parsed<i64> {
    if let Ok(integer) = source.parse::<i64>() {
        return integer
            .checked_mul(unit)
            .ok_or_else(|| "is out of range for the time unit".into());
    }
    let value = decimal(source, false)?
        .checked_mul(Decimal::from(unit))
        .ok_or("is out of range for the time unit")?;
    if !value.fract().is_zero() {
        return Err("has more precision than nanoseconds".into());
    }
    rust_decimal::prelude::ToPrimitive::to_i64(&value)
        .ok_or_else(|| "is out of range for the time unit".into())
}

fn number(part: &str) -> Parsed<u32> {
    part.parse().map_err(|_| "is not a date or time".into())
}

pub fn date(source: &str, order: DateOrder) -> Parsed<NaiveDate> {
    let parts: Vec<&str> = source
        .split(['-', '/', '.'])
        .filter(|p| !p.is_empty())
        .collect();
    let (y, m, d) = match parts.as_slice() {
        [one] if one.len() == 8 => (&one[..4], &one[4..6], &one[6..]),
        [a, b, c] => match order {
            DateOrder::Ymd => (*a, *b, *c),
            DateOrder::Mdy => (*c, *a, *b),
            DateOrder::Dmy => (*c, *b, *a),
        },
        _ => return Err("is not a date".into()),
    };
    let mut year = number(y)? as i32;
    if y.len() == 2 {
        year += 2000;
    }
    NaiveDate::from_ymd_opt(year, number(m)?, number(d)?).ok_or_else(|| "is not a real date".into())
}

/// `HH:MM[:SS[.fraction]]`, decimal comma allowed, optional AM or PM.
fn clock(source: &str) -> Parsed<(u32, u32, u32, u32)> {
    let mut s = source.trim();
    let mut half = None;
    let upper = s.to_ascii_uppercase();
    for (suffix, pm) in [("AM", false), ("PM", true)] {
        if upper.ends_with(suffix) {
            half = Some(pm);
            s = s[..s.len() - 2].trim_end();
        }
    }
    let mut parts = s.split(':');
    let mut hour = number(parts.next().ok_or("is not a time")?)?;
    let minute = number(parts.next().ok_or("is not a time")?)?;
    let last = parts.next().unwrap_or("0");
    if parts.next().is_some() {
        return Err("is not a time".into());
    }
    let (second, fraction) = match last.split_once(['.', ',']) {
        Some((second, fraction)) => (second, fraction),
        None => (last, ""),
    };
    if fraction.len() > 9 || !fraction.bytes().all(|b| b.is_ascii_digit()) {
        return Err("has more precision than nanoseconds".into());
    }
    let nanos = format!("{fraction:0<9}")
        .parse()
        .map_err(|_| "is not a time")?;
    if let Some(pm) = half {
        if hour == 0 || hour > 12 {
            return Err("is not a 12 hour time".into());
        }
        hour = hour % 12 + if pm { 12 } else { 0 };
    }
    Ok((hour, minute, number(second)?, nanos))
}

pub fn zone(name: Option<&str>) -> Parsed<Option<Tz>> {
    name.map(|name| {
        name.parse::<Tz>()
            .map_err(|_| format!("Unknown time zone {name}"))
    })
    .transpose()
}

pub struct Clock {
    pub zone: Option<Tz>,
    previous: Option<i64>,
}

impl Clock {
    pub fn new(zone: Option<Tz>) -> Self {
        Self {
            zone,
            previous: None,
        }
    }

    fn local(&mut self, wall: NaiveDateTime) -> Parsed<i64> {
        let zone = self
            .zone
            .ok_or("has no time zone; choose the time zone of the file")?;
        let nanos = |t: chrono::DateTime<Tz>| t.timestamp_nanos_opt().ok_or("is out of range");
        let value = match zone.from_local_datetime(&wall) {
            chrono::LocalResult::Single(t) => nanos(t)?,
            // The repeated hour when clocks go back: keep time moving forward.
            chrono::LocalResult::Ambiguous(early, late) => {
                let early = nanos(early)?;
                if self.previous.is_some_and(|p| early < p) {
                    nanos(late)?
                } else {
                    early
                }
            }
            chrono::LocalResult::None => {
                return Err("does not exist in this time zone (clocks went forward)".into());
            }
        };
        self.previous = Some(value);
        Ok(value)
    }

    /// Parse the time columns of one row into UTC nanoseconds.
    pub fn parse(&mut self, parts: &[&str], answers: &Answers) -> Parsed<i64> {
        let first = *parts.first().ok_or("is empty")?;
        match answers.time_format {
            TimeFormat::EpochSeconds => epoch(first, NANOS),
            TimeFormat::EpochMilliseconds => epoch(first, 1_000_000),
            TimeFormat::EpochMicroseconds => epoch(first, 1_000),
            TimeFormat::EpochNanoseconds => epoch(first, 1),
            TimeFormat::Iso => {
                let joined = parts.join("T").replace(' ', "T");
                if let Ok(t) = chrono::DateTime::parse_from_rfc3339(&joined) {
                    return t
                        .timestamp_nanos_opt()
                        .ok_or_else(|| "is out of range".into());
                }
                for format in ["%Y-%m-%dT%H:%M:%S%.f%z", "%Y-%m-%dT%H:%M:%S%.f%#z"] {
                    if let Ok(t) = chrono::DateTime::parse_from_str(&joined, format) {
                        return t
                            .timestamp_nanos_opt()
                            .ok_or_else(|| "is out of range".into());
                    }
                }
                let wall = NaiveDateTime::parse_from_str(&joined, "%Y-%m-%dT%H:%M:%S%.f")
                    .map_err(|_| "is not an ISO time")?;
                self.local(wall)
            }
            TimeFormat::DateTime => {
                let (day, time) = match parts {
                    [day, time] => (*day, *time),
                    [one] => one
                        .split_once([' ', 'T'])
                        .ok_or("needs both a date and a time")?,
                    _ => return Err("needs one or two time columns".into()),
                };
                let (h, m, s, n) = clock(time)?;
                let wall = date(day.trim(), answers.date_order)?
                    .and_hms_nano_opt(h, m, s, n)
                    .ok_or("is not a real time")?;
                self.local(wall)
            }
            TimeFormat::SecondsAfterMidnight => {
                let day = answers
                    .date
                    .as_deref()
                    .ok_or("needs the date of the trading day")?;
                let after = epoch(first, NANOS)?;
                let midnight = date(day, DateOrder::Ymd)?
                    .and_hms_opt(0, 0, 0)
                    .ok_or("is not a real date")?;
                self.local(midnight + chrono::Duration::nanoseconds(after))
            }
            TimeFormat::Excel => {
                let days = decimal(first, false)?;
                // Spreadsheet serials are floating point days: microseconds is all they hold.
                let micros = days
                    .checked_mul(Decimal::from(86_400_000_000_i64))
                    .ok_or("is out of range")?
                    .round();
                let micros =
                    rust_decimal::prelude::ToPrimitive::to_i64(&micros).ok_or("is out of range")?;
                let start = NaiveDate::from_ymd_opt(1899, 12, 30)
                    .and_then(|d| d.and_hms_opt(0, 0, 0))
                    .ok_or("is out of range")?;
                self.local(start + chrono::Duration::microseconds(micros))
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn decimals_stay_exact() {
        assert_eq!(decimal("62,40", true).unwrap().to_string(), "62.40");
        assert_eq!(decimal("1.234,5", true).unwrap().to_string(), "1234.5");
        assert!(decimal("62.40", true).is_err());
        assert_eq!(
            unscale(
                decimal("5130250000000", false).unwrap(),
                Decimal::from(1_000_000_000)
            )
            .unwrap()
            .normalize()
            .to_string(),
            "5130.25"
        );
        assert!(unscale(Decimal::ONE, Decimal::from(3)).is_err());
    }

    #[test]
    fn times_follow_daylight_saving() {
        let mut answers = Answers {
            time_format: TimeFormat::DateTime,
            date_order: DateOrder::Mdy,
            ..Default::default()
        };
        let mut clock = Clock::new(zone(Some("America/New_York")).unwrap());
        // Winter is UTC-5 and summer UTC-4.
        assert_eq!(
            clock
                .parse(&["03/05/2024", "09:30:21.849020"], &answers)
                .unwrap(),
            1_709_649_021_849_020_000
        );
        assert_eq!(
            clock.parse(&["07/05/2024", "09:30:00"], &answers).unwrap(),
            1_720_186_200_000_000_000
        );
        assert!(clock.parse(&["03/10/2024", "02:30:00"], &answers).is_err());
        let early = clock.parse(&["11/03/2024", "01:30:00"], &answers).unwrap();
        clock.parse(&["11/03/2024", "01:59:00"], &answers).unwrap();
        let late = clock.parse(&["11/03/2024", "01:30:00"], &answers).unwrap();
        assert_eq!(late - early, 3_600 * NANOS);
        answers.time_format = TimeFormat::EpochSeconds;
        assert_eq!(
            clock.parse(&["1709649000.000001"], &answers).unwrap(),
            1_709_649_000_000_001_000
        );
    }
}
