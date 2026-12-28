//! 使用独立于业务的计数器。每轮每个阶段从零开始，只有本轮工作状态持有计数器。
use super::{invalid, random, KernelResult};

const SCALE: i128 = 1_000_000;
pub(super) const MARKET: u16 = 1;
pub(super) const GLOBAL: u16 = 2;

pub(super) fn amplitude(text: &str) -> KernelResult<u32> {
    let bad = || invalid("噪声幅度须为 0 到 1 之间、最多六位小数的十进制数");
    let (mantissa, exponent) = match text.split_once(['e', 'E']) {
        None => (text, 0),
        Some((a, b)) => (a, b.parse::<i32>().map_err(|_| bad())?),
    };
    let mantissa = mantissa.strip_prefix('+').unwrap_or(mantissa);
    let (whole, fraction) = mantissa.split_once('.').unwrap_or((mantissa, ""));
    if whole.is_empty() && fraction.is_empty()
        || !whole
            .bytes()
            .chain(fraction.bytes())
            .all(|b| b.is_ascii_digit())
    {
        return Err(bad());
    }
    let digits = format!("{whole}{fraction}");
    let digits = digits.trim_start_matches('0');
    if digits.is_empty() {
        return Ok(0);
    }
    let power = 6 + i64::from(exponent) - fraction.len() as i64;
    let (digits, power) = if power < 0 {
        let end = digits
            .len()
            .checked_sub((-power) as usize)
            .ok_or_else(bad)?;
        if !digits[end..].bytes().all(|b| b == b'0') {
            return Err(bad());
        }
        (&digits[..end], 0)
    } else {
        (digits, power)
    };
    if power > 6 || digits.len() > 7 {
        return Err(bad());
    }
    digits
        .parse::<u32>()
        .ok()
        .and_then(|n| n.checked_mul(10u32.pow(power as u32)))
        .filter(|&n| n <= SCALE as u32)
        .ok_or_else(bad)
}

pub(super) struct Noise {
    seed: u64,
    tick: u32,
    stream: u32,
    amplitude: u32,
}

impl Noise {
    pub(super) fn new(seed: u64, tick: u32, channel: u16, stage: u16, amplitude: u32) -> Self {
        Self {
            seed,
            tick,
            stream: (u32::from(channel) << 16) | u32::from(stage),
            amplitude,
        }
    }

    pub(super) fn wide(&self, value: i128, seq: &mut u64) -> KernelResult<i128> {
        if self.amplitude == 0 {
            return Ok(value);
        }
        let width = u64::from(self.amplitude) * 2 + 1;
        let cutoff = width.wrapping_neg() % width;
        let k = loop {
            let x = random::draw_stream(self.seed, self.tick, self.stream, seq)?;
            if x >= cutoff {
                break i128::from(x % width) - i128::from(self.amplitude);
            }
        };
        let scaled = value.checked_mul(SCALE + k).ok_or("信息加噪乘积溢出")?;
        Ok(crate::fixed::round_even(scaled, SCALE))
    }

    pub(super) fn value(&self, value: i64, seq: &mut u64) -> KernelResult<i64> {
        self.wide(value.into(), seq)?
            .try_into()
            .map_err(|_| invalid("信息加噪写回溢出"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn decimal_and_zero_stream() {
        for text in ["0.05", "0.050000", ".05", "5e-2"] {
            assert_eq!(amplitude(text).unwrap(), 50000);
        }
        for text in [
            "-0.1",
            "0.0000001",
            "nan",
            "1.000001",
            "",
            "e5",
            "2e2147483647",
        ] {
            assert!(amplitude(text).is_err());
        }
        let mut seq = 0;
        assert_eq!(
            Noise::new(0, 1, MARKET, 1, 0)
                .value(i64::MAX, &mut seq)
                .unwrap(),
            i64::MAX
        );
        assert_eq!(seq, 0);
    }
    #[test]
    fn sample_uses_closed_range_and_ties_to_even() {
        let n = Noise::new(42, 1, MARKET, 0, 50000);
        let mut seq = 0;
        for _ in 0..256 {
            let mut same = seq;
            let scaled = n.value(1_000_000, &mut seq).unwrap();
            assert!((950_000..=1_050_000).contains(&scaled));
            let v = n.value(500_000, &mut same).unwrap();
            assert_eq!(v, scaled / 2 + (scaled % 2) * (scaled / 2 % 2));
            assert_eq!(seq, same);
        }
    }
}
