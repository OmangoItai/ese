//! Counter-based loader streams. Object position and draw number are independent
//! of entity IDs, chunk boundaries, invocation order, and the runtime PRNG.
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;

#[derive(Clone, Copy)]
pub(crate) struct Stream([u32; 2]);

fn identity(seed: u64, fields: [&str; 3]) -> Vec<u8> {
    let mut data = seed.to_le_bytes().to_vec();
    for field in fields {
        data.extend_from_slice(&(field.len() as u32).to_le_bytes());
        data.extend_from_slice(field.as_bytes());
    }
    data
}

impl Stream {
    pub(crate) fn new(seed: u64, category: &str, batch_key: &str, field_key: &str) -> Self {
        let bytes = Sha256::digest(identity(seed, [category, batch_key, field_key]));
        Self([
            u32::from_le_bytes(bytes[0..4].try_into().unwrap()),
            u32::from_le_bytes(bytes[4..8].try_into().unwrap()),
        ])
    }

    pub(crate) fn at(self, index: u64) -> Draws {
        Draws {
            stream: self,
            index,
            draw: Some(0),
        }
    }

    fn words(self, index: u64, draw: u64) -> [u32; 4] {
        let [mut k0, mut k1] = self.0;
        let mut c = [
            index as u32,
            (index >> 32) as u32,
            draw as u32,
            (draw >> 32) as u32,
        ];
        for _ in 0..10 {
            let m0 = 0xd2511f53u64 * u64::from(c[0]);
            let m1 = 0xcd9e8d57u64 * u64::from(c[2]);
            c = [
                (m1 >> 32) as u32 ^ c[1] ^ k0,
                m1 as u32,
                (m0 >> 32) as u32 ^ c[3] ^ k1,
                m0 as u32,
            ];
            k0 = k0.wrapping_add(0x9e3779b9);
            k1 = k1.wrapping_add(0xbb67ae85);
        }
        c
    }
}

pub(crate) struct Draws {
    stream: Stream,
    index: u64,
    draw: Option<u64>,
}

impl Draws {
    pub(crate) fn next_u64(&mut self) -> Result<u64, String> {
        let d = self.draw.ok_or("CAPACITY: random draw index exhausted")?;
        self.draw = d.checked_add(1);
        let [lo, hi, _, _] = self.stream.words(self.index, d);
        Ok(u64::from(lo) | (u64::from(hi) << 32))
    }

    pub(crate) fn below(&mut self, n: u128) -> Result<u64, String> {
        below(n, || self.next_u64())
    }

    pub(crate) fn sample(&mut self, n: usize, k: usize) -> Result<Vec<usize>, String> {
        sample(n, k, |bound| self.below(bound))
    }
}

fn below(n: u128, mut next: impl FnMut() -> Result<u64, String>) -> Result<u64, String> {
    const SPACE: u128 = 1 << 64;
    if n == 0 || n > SPACE {
        return Err("CAPACITY: integral range must have 1..=2^64 values".into());
    }
    if n == SPACE {
        return next();
    }
    let n = n as u64;
    let threshold = n.wrapping_neg() % n;
    loop {
        let product = u128::from(next()?) * u128::from(n);
        if product as u64 >= threshold {
            return Ok((product >> 64) as u64);
        }
    }
}

// Partial Fisher–Yates. The first i positions are never read again, so only
// remember substitutions in the unsampled tail, in O(k) space.
fn sample(
    n: usize,
    k: usize,
    mut draw: impl FnMut(u128) -> Result<u64, String>,
) -> Result<Vec<usize>, String> {
    if k > n {
        return Err("SCHEMA: sample exceeds candidate count".into());
    }
    let mut swaps = BTreeMap::new();
    let mut selected = Vec::with_capacity(k);
    for i in 0..k {
        let j = i + draw((n - i) as u128)? as usize;
        let previous = swaps.remove(&i).unwrap_or(i);
        selected.push(if i == j {
            previous
        } else {
            swaps.insert(j, previous).unwrap_or(j)
        });
    }
    Ok(selected)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn philox_and_encoding_vectors() {
        assert_eq!(
            Stream([0; 2]).words(0, 0),
            [0x6627e8d5, 0xe169c58d, 0xbc57ac4c, 0x9b00dbd8]
        );
        let data = identity(42, ["entity", "auto:0", "f:wage"]);
        let text: String = data.iter().map(|x| format!("{x:02x}")).collect();
        assert_eq!(
            text,
            "2a0000000000000006000000656e74697479060000006175746f3a3006000000663a77616765"
        );
        let stream = Stream::new(42, "entity", "auto:0", "f:wage");
        assert_eq!(stream.0, [0x58a9482c, 0x45b75e5d]);
        assert_eq!(
            stream.words(0, 0),
            [0x58516858, 0x4e61246a, 0x57a60fb7, 0x4ba04a57]
        );
        assert_eq!(stream.at(0).next_u64().unwrap(), 0x4e61246a58516858);
    }

    #[test]
    fn rejection_and_shuffle_vectors() {
        let mut words = [0, u64::MAX].into_iter();
        assert_eq!(below(10, || Ok(words.next().unwrap())).unwrap(), 9);
        assert_eq!(words.next(), None);
        let mut words = [u64::MAX, 0].into_iter();
        let positions = sample(3, 2, |n| below(n, || Ok(words.next().unwrap()))).unwrap();
        assert_eq!(
            positions.iter().map(|&i| [2, 5, 9][i]).collect::<Vec<_>>(),
            [9, 5]
        );
        assert_eq!(below(1 << 64, || Ok(u64::MAX)).unwrap(), u64::MAX);
        assert!(below((1 << 64) + 1, || Ok(0)).is_err());
        let mut end = Stream([1, 2]).at(3);
        end.draw = Some(u64::MAX);
        assert!(end.next_u64().is_ok());
        assert!(end.next_u64().is_err());
    }

    #[test]
    fn acceptance_intervals_and_sparse_swaps() {
        for n in [
            1u128,
            2,
            3,
            5,
            7,
            10,
            12345,
            (1 << 63) + 1,
            u64::MAX as u128,
        ] {
            let remainder = (1u128 << 64) % n;
            for z in [0, 1, 2, 3, u64::MAX / 2, u64::MAX - 1, u64::MAX] {
                let mut seen = 0;
                let actual = below(n, || {
                    seen += 1;
                    Ok(if seen == 1 { z } else { u64::MAX })
                })
                .unwrap();
                let m = n * u128::from(z);
                assert_eq!(seen, 1 + usize::from(m % (1u128 << 64) < remainder));
                assert_eq!(
                    actual,
                    if seen == 1 {
                        (m >> 64) as u64
                    } else {
                        (n - 1) as u64
                    }
                );
            }
        }
        let stream = Stream::new(8, "entity", "钢厂", "f:products");
        for index in 0..64 {
            let mut expected: Vec<_> = (0..20).collect();
            let mut draws = stream.at(index);
            for i in 0..20 {
                let j = i + draws.below((20 - i) as u128).unwrap() as usize;
                expected.swap(i, j);
            }
            assert_eq!(stream.at(index).sample(20, 20).unwrap(), expected);
        }
    }
}
