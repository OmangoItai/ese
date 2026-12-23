//! 输入为存储整数。分母为正，保留精确余数到写入时，居中取偶。
pub(crate) fn round_even(n: i128, d: i128) -> i128 {
    let q = n.div_euclid(d);
    let r = n.rem_euclid(d);
    q + i128::from(r > d - r || (r == d - r && q % 2 != 0))
}

// 先除税率分母并保留余数，避免乘以分子时放大中间值。
// 对整数部分再除世界单位，比较合并余数与半个单位。
pub(crate) fn tax(product: i128, unit: i128, ratio: (i64, i64)) -> i128 {
    let (a, b) = (i128::from(ratio.0), i128::from(ratio.1));
    let tail = product % b * a;
    let whole = product / b * a + tail / b;
    if unit == 1 {
        let r = tail % b;
        return whole + i128::from(r > b - r || (r == b - r && whole % 2 != 0));
    }
    let q = whole / unit;
    let r = whole % unit;
    q + i128::from(r > unit / 2 || (r == unit / 2 && (tail % b != 0 || q % 2 != 0)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_tax_rounds_only_once() {
        for unit in [1, 10, 100] {
            for product in 0..501 {
                for b in 1..10 {
                    for a in 0..=b {
                        assert_eq!(
                            tax(product, unit, (a, b)),
                            round_even(product * a as i128, unit * b as i128)
                        );
                    }
                }
            }
        }
        let max = i64::MAX as i128;
        assert_eq!(tax(max * max, 10_i128.pow(38), (i64::MAX, i64::MAX)), 1);
    }
}
