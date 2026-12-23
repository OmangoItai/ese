use super::{invalid, KernelResult, State};
fn splitmix64(mut z: u64) -> u64 {
    z = z.wrapping_add(0x9e3779b97f4a7c15);
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb);
    z ^ (z >> 31)
}

pub(super) fn draw(seed: u64, tick: u32, seq: &mut u64) -> KernelResult<u64> {
    let value = splitmix64(seed ^ splitmix64(tick as u64) ^ *seq);
    *seq = seq.checked_add(1).ok_or_else(|| invalid("PRNG 序号溢出"))?;
    Ok(value)
}

impl State {
    pub(super) fn draw(&mut self) -> KernelResult<u64> {
        draw(self.seed, self.tick, &mut self.seq)
    }
}
