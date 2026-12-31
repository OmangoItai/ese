use super::*;

#[test]
fn continuous_golden_vectors() {
    const Z: u64 = 0x4e61246a58516858;
    let u = as241::unit(Z);
    assert_eq!(u.to_bits(), 0x3fd398491a96145a);
    let tenth = from_rational(&BigRational::new(1.into(), 10.into())).unwrap();
    assert_eq!(tenth.to_bits(), 0x3fb999999999999a);
    assert_eq!(
        binary("Add", tenth, 0.2).unwrap().to_bits(),
        0x3fd3333333333334
    );
    for (input, expected) in [
        (u, 0xbfe0372ff949e1e6),
        (0.5, 0),
        (as241::unit(0), 0xc0206b48528ccb75),
        (as241::unit(u64::MAX), 0x40206b48528ccb75),
        (f64::from_bits(0.075f64.to_bits() - 1), 0xbff7085226d3e522),
        (0.075, 0xbff7085226d3e523),
        (f64::from_bits(0.075f64.to_bits() + 1), 0xbff7085226d3e523),
        (0.925, 0x3ff7085226d3e524),
        (f64::from_bits(0.925f64.to_bits() - 1), 0x3ff7085226d3e521),
    ] {
        assert_eq!(as241(input).unwrap().to_bits(), expected, "{input:?}");
    }
    for (result, expected) in [
        (normal(Z, 8.0, 1.0, false), 0x401df91a00d6c3c3),
        (normal(Z, 8.0, 1.0, true), 0x409c0f9cb4ce17c1),
        (ln(0.5), 0xbfe62e42fefa39ef),
        (ln(0.1), 0xc0026bb1bbb55515),
        (sqrt(2.0), 0x3ff6a09e667f3bcd),
        (exp(1.0), 0x4005bf0a8b145769),
        (exp(-1.0), 0x3fd78b56362cef38),
    ] {
        assert_eq!(result.unwrap().to_bits(), expected);
    }
}

#[test]
fn rational_ties_include_zero_normal_boundary_and_overflow() {
    let den = BigInt::one() << 1075usize;
    for (n, bits) in [
        (1, 0),
        (3, 2),
        (5, 2),
        (2 * HIDDEN - 1, HIDDEN),
        (2 * HIDDEN + 1, HIDDEN),
    ] {
        let x = BigRational::new(n.into(), den.clone());
        assert_eq!(from_rational(&x).unwrap().to_bits(), bits);
        assert_eq!(from_rational(&-x).unwrap().to_bits(), bits | SIGN);
    }
    let midpoint = (BigInt::one() << 1024usize) - (BigInt::one() << 970usize);
    assert!(from_rational(&BigRational::from_integer(midpoint.clone())).is_err());
    assert_eq!(
        from_rational(&BigRational::from_integer(midpoint - 1)).unwrap(),
        f64::MAX
    );
    assert_eq!(
        to_rational(0.1).unwrap(),
        BigRational::new(3602879701896397u64.into(), 36028797018963968u64.into())
    );
}

#[test]
fn domains_signed_zero_and_subnormals() {
    for invalid in [
        ln(0.0),
        ln(-1.0),
        sqrt(-0.1),
        exp(f64::NAN),
        exp(710.0),
        as241(0.0),
        as241(1.0),
        normal(1, 0.0, -1.0, false),
        binary("Div", 0.0, -0.0),
        binary("Mul", f64::MAX, 2.0),
        binary("Max", 0.0, f64::INFINITY),
    ] {
        assert!(invalid.unwrap_err().starts_with("NUMERIC"));
    }
    assert_eq!(sqrt(-0.0).unwrap().to_bits(), SIGN);
    assert_eq!(
        sqrt(f64::from_bits(1)).unwrap().to_bits(),
        (1023 - 537) << 52
    );
    assert_eq!(ln(1.0).unwrap().to_bits(), 0);
    assert_eq!(exp(-0.0).unwrap(), 1.0);
    assert_eq!(exp(-745.0).unwrap().to_bits(), 1);
    assert_eq!(exp(-746.0).unwrap().to_bits(), 0);
    assert_eq!(binary("Div", f64::from_bits(3), 2.0).unwrap().to_bits(), 2);
    assert_eq!(binary("Min", 0.0, -0.0).unwrap().to_bits(), SIGN);
    assert_eq!(binary("Max", -0.0, 0.0).unwrap().to_bits(), 0);
}

#[test]
fn refinement_distinguishes_sides_of_a_near_midpoint() {
    // For d = 6 * 2^-52, d - d²/2 lies exactly 4.5 ulps below d.
    // The next term of ln(1+d) is positive and smaller than 2^-149.
    let d = (973u64 << 52) + HIDDEN / 2;
    assert_eq!(
        ln(f64::from_bits(1.0f64.to_bits() + 6)).unwrap().to_bits(),
        d - 4
    );
    // exp(2^-53) is just over the midpoint between 1 and its successor.
    let half = 970u64 << 52;
    assert_eq!(
        exp(f64::from_bits(half)).unwrap().to_bits(),
        1.0f64.to_bits() + 1
    );
    assert_eq!(exp(f64::from_bits(half - 1)).unwrap(), 1.0);
}

#[test]
fn all_exponents_round_trip_and_three_quantile_branches_mirror() {
    // Reproducible significands, including both ends of the normal range.
    let mut word = 0x4e61246a58516858u64;
    for exponent in 0..0x7ffu64 {
        word = word.wrapping_mul(6364136223846793005).wrapping_add(1);
        let bits = (word & (SIGN | (HIDDEN - 1))) | (exponent << 52);
        let exact = to_rational(f64::from_bits(bits)).unwrap();
        assert_eq!(from_rational(&exact).unwrap().to_bits(), bits);
    }
    for _ in 0..64 {
        word = word.wrapping_mul(6364136223846793005).wrapping_add(1);
        // u in [1/4, 3/8), [1/32, 1/16), or below 2^-37, respectively.
        let draws = [(word >> 3) | (1 << 62), (word >> 5) | (1 << 59), word >> 37];
        for draw in draws {
            let lower = normal(draw, 0.0, 1.0, false).unwrap().to_bits();
            let upper = normal(!draw, 0.0, 1.0, false).unwrap().to_bits();
            assert_eq!(lower, upper | SIGN);
            assert_eq!(upper & SIGN, 0);
        }
    }
}
