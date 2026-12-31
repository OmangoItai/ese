use pyo3::FromPyObject;

#[derive(FromPyObject)]
pub(crate) struct Decimal {
    pub negative: bool,
    pub digits: String,
    pub exponent: i32,
}

impl Decimal {
    pub(super) fn validate(&self) -> Result<(), String> {
        let n = self.digits.len();
        if n == 0
            || !self.digits.as_bytes().iter().all(u8::is_ascii_digit)
            || (self.digits.starts_with('0') && (n != 1 || self.negative || self.exponent != 0))
        {
            return Err("NUMERIC: noncanonical decimal".into());
        }
        if n > 4096 || self.exponent < -4095 || self.exponent > 4096 - n as i32 {
            return Err("NUMERIC: literal or rational exceeds 4096 digits".into());
        }
        Ok(())
    }

    pub(super) fn nonnegative(&self, precision: u32, integer: bool) -> Result<i64, String> {
        self.validate()?;
        if self.negative {
            return Err("NUMERIC: negative initial value".into());
        }
        if integer
            && self.exponent < 0
            && self.digits.trim_end_matches('0').len() as i32
                > self.digits.len() as i32 + self.exponent
        {
            return Err("NUMERIC: population must be integral".into());
        }
        self.stored(precision)
    }

    /// Round the exact decimal at its write boundary. Only the integer part
    /// needs to fit in a machine register, even for a 4096-digit coefficient.
    pub(super) fn stored(&self, precision: u32) -> Result<i64, String> {
        let point = self.digits.len() as i64 + i64::from(self.exponent) + i64::from(precision);
        if self.digits == "0" || point < 0 {
            return Ok(0);
        }
        if point > 19 {
            return Err("NUMERIC: fixed-point i64 overflow".into());
        }
        let point = point as usize;
        let (whole, frac) = self
            .digits
            .as_bytes()
            .split_at(point.min(self.digits.len()));
        let mut value = whole
            .iter()
            .fold(0i128, |n, digit| n * 10 + i128::from(digit - b'0'));
        value *= 10i128.pow((point - whole.len()) as u32);
        if let Some((&head, tail)) = frac.split_first() {
            if head > b'5' || (head == b'5' && (value % 2 != 0 || tail.iter().any(|&d| d != b'0')))
            {
                value += 1;
            }
        }
        i64::try_from(if self.negative { -value } else { value })
            .map_err(|_| "NUMERIC: fixed-point i64 overflow".into())
    }
}
