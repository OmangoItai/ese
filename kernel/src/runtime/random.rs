use super::{invalid, KernelResult};

pub(super) fn draw(seed: u64, tick: u32, seq: &mut u64) -> KernelResult<u64> {
    draw_stream(seed, tick, 0, seq)
}

pub(super) fn draw_stream(seed: u64, tick: u32, stream: u32, seq: &mut u64) -> KernelResult<u64> {
    let key = [seed as u32, (seed >> 32) as u32];
    let counter = [tick, stream, *seq as u32, (*seq >> 32) as u32];
    *seq = seq.checked_add(1).ok_or_else(|| invalid("PRNG 序号溢出"))?;
    let [lo, hi, _, _] = crate::philox::words(key, counter);
    Ok(u64::from(lo) | (u64::from(hi) << 32))
}

#[test]
fn adjacent_seeds_do_not_permute_the_same_draws() {
    let mut seen = std::collections::HashSet::new();
    for seed in 0..10 {
        let mut seq = 0;
        for _ in 0..100 {
            assert!(seen.insert(draw(seed, 1, &mut seq).unwrap()));
        }
    }
}
