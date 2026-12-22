//! Exact scalar values for user-defined canonical schema fields.
//!
//! Decimal values are always carried as a scaled integer ([`i256`]) so that
//! exact financial quantities never pass through floating point. A value of
//! scale `s` represents the number `coefficient / 10^s`.

use arrow_buffer::i256;

/// A parsed, type-checked field value before it is written into a column.
#[derive(Debug, Clone, PartialEq)]
pub enum Scalar {
    Boolean(bool),
    Signed(i128),
    Unsigned(u128),
    Float(f64),
    /// Exact decimal scaled to the declared schema scale.
    Decimal(i256),
    Text(String),
    Binary(Vec<u8>),
    Timestamp(i64),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DecimalParseError(pub String);

/// Parse an exact decimal literal into a coefficient and fractional scale.
///
/// Accepted forms: optional sign, digits, optional decimal point, optional
/// scientific exponent (`1.5e-8`). No rounding is ever performed.
pub fn parse_exact_decimal(text: &str) -> Result<(i256, u32), DecimalParseError> {
    let error = |message: &str| DecimalParseError(format!("{message}: {text:?}"));
    let trimmed = text.trim();
    if trimmed.is_empty() {
        return Err(error("empty decimal literal"));
    }
    let (negative, rest) = match trimmed.as_bytes()[0] {
        b'+' => (false, &trimmed[1..]),
        b'-' => (true, &trimmed[1..]),
        _ => (false, trimmed),
    };
    let (mantissa, exponent) = match rest.find(['e', 'E']) {
        Some(index) => {
            let exp = rest[index + 1..]
                .parse::<i32>()
                .map_err(|_| error("invalid decimal exponent"))?;
            (&rest[..index], exp)
        }
        None => (rest, 0),
    };
    let mut digits = String::with_capacity(mantissa.len());
    let mut fractional: i32 = 0;
    let mut seen_point = false;
    for byte in mantissa.bytes() {
        match byte {
            b'0'..=b'9' => {
                digits.push(char::from(byte));
                if seen_point {
                    fractional += 1;
                }
            }
            b'.' if !seen_point => seen_point = true,
            b'_' => {}
            _ => return Err(error("invalid decimal digit")),
        }
    }
    if digits.is_empty() {
        return Err(error("decimal literal has no digits"));
    }
    let scale_raw = fractional - exponent;
    // Reject literals requiring a scale that cannot be represented.
    if !(-400..=400).contains(&scale_raw) {
        return Err(error("decimal exponent out of range"));
    }
    let coefficient: i256 = digits
        .parse::<i256>()
        .map_err(|_| error("decimal coefficient exceeds 76 digits"))?;
    let coefficient = if negative {
        coefficient
            .checked_neg()
            .ok_or_else(|| error("decimal negation overflow"))?
    } else {
        coefficient
    };
    if scale_raw < 0 {
        let shift = u32::try_from(-scale_raw).map_err(|_| error("decimal exponent"))?;
        let scaled = scale_up(coefficient, shift).ok_or_else(|| error("decimal overflow"))?;
        Ok((scaled, 0))
    } else {
        let scale = u32::try_from(scale_raw).map_err(|_| error("decimal exponent"))?;
        Ok((coefficient, scale))
    }
}

/// Multiply by `10^shift` without overflow.
pub fn scale_up(value: i256, shift: u32) -> Option<i256> {
    if shift > 76 {
        return None;
    }
    let mut result = value;
    let ten = i256::from_i128(10);
    for _ in 0..shift {
        result = result.checked_mul(ten)?;
    }
    Some(result)
}

/// Number of decimal digits in `|value|`, with zero counting as one digit.
pub fn decimal_digits(value: i256) -> u32 {
    let text = value.to_string();
    text.trim_start_matches('-').len() as u32
}

/// Convert a parsed decimal to a target `(precision, scale)` exactly.
///
/// Fails when the value has more fractional digits than the target scale
/// (unless the excess digits are zero) or more integer digits than the
/// precision allows.
pub fn rescale_exact(
    coefficient: i256,
    source_scale: u32,
    precision: u8,
    scale: i8,
) -> Result<i256, DecimalParseError> {
    let target_scale =
        u32::try_from(scale).map_err(|_| DecimalParseError("negative decimal scale".to_owned()))?;
    let mut value = coefficient;
    if source_scale < target_scale {
        value = scale_up(value, target_scale - source_scale)
            .ok_or_else(|| DecimalParseError("decimal overflow while scaling".to_owned()))?;
    } else if source_scale > target_scale {
        let ten = i256::from_i128(10);
        let mut current = source_scale;
        while current > target_scale {
            if value % ten != i256::ZERO {
                return Err(DecimalParseError(format!(
                    "value has more than {target_scale} fractional digits"
                )));
            }
            value /= ten;
            current -= 1;
        }
    }
    let digits = decimal_digits(value);
    if digits > u32::from(precision) {
        return Err(DecimalParseError(format!(
            "value requires {digits} digits, exceeding precision {precision}"
        )));
    }
    Ok(value)
}
