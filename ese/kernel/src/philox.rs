//! Philox4x32-10 shared by the loader and runtime, each with its own coordinates.
pub(crate) fn words([mut k0, mut k1]: [u32; 2], mut c: [u32; 4]) -> [u32; 4] {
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
