//! Expected binary64 encodings produced by tools/checks/check_loader_math.py.
use super::continuous;

#[test]
fn mpfr() {
    let data = match std::env::var_os("ESE_MPFR_VECTORS") {
        Some(path) => std::fs::read_to_string(path).unwrap(),
        None => include_str!("mpfr.txt").to_owned(),
    };
    let parse = |s| f64::from_bits(u64::from_str_radix(s, 16).unwrap());
    for line in data.lines() {
        let mut fields = line.split_ascii_whitespace();
        let op = fields.next().unwrap();
        let x = parse(fields.next().unwrap());
        let y = parse(fields.next().unwrap());
        let expected = fields.next().unwrap();
        let actual = match op {
            "ln" => continuous::ln(x),
            "sqrt" => continuous::sqrt(x),
            "exp" => continuous::exp(x),
            op => continuous::binary(op, x, y),
        };
        if expected == "overflow" {
            assert!(actual.unwrap_err().starts_with("NUMERIC"), "{line}");
        } else {
            assert_eq!(
                actual.unwrap().to_bits(),
                parse(expected).to_bits(),
                "{line}"
            );
        }
    }
    assert!(data.lines().count() >= 84);
}
