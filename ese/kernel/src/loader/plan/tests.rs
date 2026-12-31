use super::rule::{CandidateGood, Instruction};
use super::*;
use crate::encode_world;
use num_rational::BigRational as Q;

fn literal(digits: &str, exponent: i32) -> Decimal {
    Decimal {
        negative: digits.starts_with('-'),
        digits: digits.trim_start_matches('-').into(),
        exponent,
    }
}

fn field(digits: &str) -> NumericFieldPlan {
    NumericFieldPlan {
        base: NumericRule::Constant(literal(digits, 0)),
        segments: Vec::new(),
        bounds: None,
    }
}

#[test]
fn uniform_and_strict_choice_golden_vectors() {
    let z = 0x4e61_246a_5851_6858;
    let exact =
        arithmetic::uniform(&Q::from_integer(80.into()), &Q::from_integer(40.into()), z).unwrap();
    assert_eq!(
        exact,
        Q::new(
            425413235942852793205u128.into(),
            4611686018427387904u64.into()
        )
    );
    assert_eq!(arithmetic::write(&exact, 2, false).unwrap(), 9225);
    let table = arithmetic::Choices::new(
        &[literal("10", 0), literal("20", 0)],
        Some(&[
            literal("11295670893732352177", 0),
            literal("25597817253686751055", 0),
        ]),
        false,
    )
    .unwrap();
    assert_eq!(table.sample(z).unwrap(), Q::from_integer(20.into()));
    assert_eq!(table.sample(z - 1).unwrap(), Q::from_integer(10.into()));
}

fn households(p: &mut ExpansionPlan) -> &mut Household {
    let BatchFields::Household(h) = &mut p.batches[0].fields else {
        unreachable!()
    };
    h
}

fn ref_rule(key: &str) -> NumericRule {
    NumericRule::Expression(vec![Instruction::Reference(key.into())])
}

#[test]
fn variable_clips_before_reference_without_reseeding() {
    let make = || {
        let mut p = plan();
        p.batches[0].variables.push(VariableDecl {
            key: "scale".into(),
            rule: NumericRule::Uniform(literal("4", 0), literal("8", 0)),
            bounds: Some(Bounds {
                low: None,
                high: Some(literal("3", 0)),
            }),
        });
        households(&mut p).money.base = NumericRule::Expression(vec![
            Instruction::Reference("scale".into()),
            Instruction::Literal(literal("2", 0)),
            Instruction::Binary("Mul".into()),
        ]);
        households(&mut p).people_per_household.base =
            NumericRule::Uniform(literal("1", 0), literal("5", 0));
        p
    };
    let (w, diagnostics) = make().expand_with_diagnostics(17).unwrap();
    assert_eq!(diagnostics.len(), 1);
    assert_eq!(diagnostics[0].count, 100);
    assert_eq!(diagnostics[0].batch_index, 0);
    assert_eq!(diagnostics[0].field_path, "v:scale");
    assert_eq!(diagnostics[0].expected, "3");
    for &(people, money) in w.definition().unwrap().households.values() {
        assert!((1..=5).contains(&people));
        assert_eq!(money, 600);
    }
    assert_eq!(
        encode_world(&w).unwrap(),
        encode_world(&make().expand(1).unwrap()).unwrap()
    );
    let mut manual = make();
    manual.batches[0].variables[0].rule = NumericRule::Constant(literal("6", 0));
    assert!(manual.validate().is_err());
    manual.batches[0].variables[0].bounds = None;
    manual.batches[0].count = 0;
    households(&mut manual).money.bounds = Some(Bounds {
        low: None,
        high: Some(literal("10", 0)),
    });
    assert!(manual
        .validate()
        .unwrap_err()
        .contains("constant outside bounds"));
}

#[test]
fn invalid_graph_and_numeric_failure_cannot_be_clipped() {
    let mut p = plan();
    let variable = |key: &str, rule| VariableDecl {
        key: key.into(),
        rule,
        bounds: None,
    };
    p.batches[0].variables = vec![variable("a", ref_rule("b")), variable("b", ref_rule("a"))];
    assert!(p.validate().is_err());
    p.batches[0].variables = vec![
        variable("b", NumericRule::Constant(literal("2", 0))),
        variable("a", NumericRule::Constant(literal("1", 0))),
    ];
    assert!(p.validate().is_err());
    p.batches[0].variables.clear();
    households(&mut p).people_per_household.base =
        NumericRule::Normal(literal("0", 0), literal("1", 0), false);
    assert!(p.validate().is_err());
    households(&mut p).people_per_household = field("1");
    p.batches[0].variables = vec![variable(
        "x",
        NumericRule::Choice(vec![literal("1", 4095)], None),
    )];
    let f = &mut households(&mut p).money;
    f.base = NumericRule::Expression(vec![
        Instruction::Reference("x".into()),
        Instruction::Literal(literal("10", 0)),
        Instruction::Binary("Mul".into()),
    ]);
    f.bounds = Some(Bounds {
        low: None,
        high: Some(literal("1", 0)),
    });
    let error = p.expand(2).unwrap_err();
    assert!(error.contains("4096") && error.contains("auto:0[0].money"));
}

#[test]
fn sampled_products_and_overrides_bound_sparse_records() {
    let mut p = plan();
    p.recipes.push(RecipePlan {
        key: "r".into(),
        recipe_id: 0,
        inputs: vec![],
        outputs: vec![StaticHolding {
            good_id: 2,
            qty: literal("1", 0),
        }],
        workers: 0,
        duration: 0,
        source: 0,
    });
    let candidate = || CandidateGood {
        good_id: 2,
        good_key: "good:0".into(),
    };
    let products = FieldPlan {
        base: ProductRule::Sample {
            k: 1,
            candidates: vec![candidate()],
        },
        segments: vec![OverrideSegment {
            start: 5,
            stop: 10,
            rule: ProductRule::Explicit(vec![]),
            source: 0,
        }],
    };
    let mut stock = field("3");
    stock.segments.push(OverrideSegment {
        start: 8,
        stop: 25,
        rule: NumericRule::Constant(literal("0", 0)),
        source: 0,
    });
    let b = &mut p.batches[0];
    b.kind = "Enterprise".into();
    b.fields = BatchFields::Enterprise(Enterprise {
        products,
        wage: field("10"),
        money: field("0"),
        stock: vec![],
        stock_per_product: Some(stock),
        industry: None,
        labels: FieldPlan {
            base: vec![],
            segments: vec![],
        },
    });
    let BatchFields::Enterprise(e) = &mut b.fields else {
        unreachable!()
    };
    e.products.base = ProductRule::Sample {
        k: 1,
        candidates: vec![candidate(), candidate()],
    };
    assert!(p.validate().is_err());
    let BatchFields::Enterprise(e) = &mut p.batches[0].fields else {
        unreachable!()
    };
    e.products.base = ProductRule::Sample {
        k: 1,
        candidates: vec![candidate()],
    };
    assert_eq!(p.dimensions().2, 80);
    let world = p.expand(7).unwrap();
    assert_eq!(world.ledger().slots().count(), 80);
}

fn plan() -> ExpansionPlan {
    let institution = |entity_id, kind: &str| InstitutionPlan {
        entity_id,
        kind: kind.into(),
        money: literal("0", 0),
        stock: vec![],
        label_ids: vec![],
        source: 0,
    };
    ExpansionPlan {
        format_version: 1,
        generator_version: 1,
        revision: 9,
        seed: 42,
        precision: 2,
        rate_precision: 6,
        pay_period: 30,
        tax_ratio: (1, 10),
        institutions: vec![institution(1, "Bank"), institution(2, "Government")],
        goods: vec![GoodPlan {
            good_id: 2,
            key: "good:0".into(),
            label_ids: vec![0, 2],
            delivery_duration: 4,
            source: 0,
        }],
        initial_mi: vec![InitialPricePlan {
            good_id: 2,
            rule: NumericRule::Constant(literal("125", -2)),
            source: 0,
        }],
        batches: vec![BatchPlan {
            key: "auto:0".into(),
            kind: "Household".into(),
            first_entity_id: 3,
            count: 100,
            variables: vec![],
            fields: BatchFields::Household(Household {
                people_per_household: field("3"),
                money: field("500"),
                labels: FieldPlan {
                    base: vec![],
                    segments: vec![],
                },
            }),
            source: 0,
        }],
        recipes: vec![],
        sources: vec![SourceSpan {
            origin: "tests".into(),
            line: 1,
            column: 0,
        }],
    }
}

#[test]
fn decimal_rounds_once_and_preserves_population() {
    for (digits, exponent, p, expected) in [
        ("5", -3, 2, 0),
        ("15", -3, 2, 2),
        ("-15", -3, 2, -2),
        ("25", -3, 2, 2),
        ("125", -2, 2, 125),
        ("1", -4, 6, 100),
        ("0", 0, 38, 0),
        ("9223372036854775807", 0, 0, i64::MAX),
        ("-9223372036854775808", 0, 0, i64::MIN),
    ] {
        let d = literal(digits, exponent);
        d.validate().unwrap();
        assert_eq!(d.stored(p).unwrap(), expected);
    }
    assert_eq!(literal("30", -1).nonnegative(0, true).unwrap(), 3);
    assert!(literal("31", -1).nonnegative(0, true).is_err());
    assert!(literal("92233720368547758075", -1).stored(0).is_err());
    let long = format!("25{}1", "0".repeat(4093));
    assert_eq!(literal(&long, -4095).nonnegative(0, false).unwrap(), 3);
    for invalid in ["01", "-0", "NaN", "", &"2".repeat(4097)] {
        assert!(literal(invalid, 0).validate().is_err());
    }
    assert!(literal("1", i32::MIN).validate().is_err());
    assert!(literal("1", i32::MAX).validate().is_err());
}

#[test]
fn reject_bad_plans_before_reserving_entities() {
    let mut bad = plan();
    bad.format_version += 1;
    assert!(bad.validate().unwrap_err().starts_with("VERSION"));
    bad = plan();
    bad.batches[0].count = u32::MAX;
    assert!(bad.validate().unwrap_err().starts_with("CAPACITY"));
    bad = plan();
    bad.batches[0].first_entity_id = 2;
    assert!(bad.validate().is_err());
    bad = plan();
    bad.batches[0].kind = "Enterprise".into();
    assert!(bad.validate().is_err());
    bad = plan();
    bad.institutions[1].entity_id = 1;
    assert!(bad.validate().is_err());
    bad = plan();
    bad.initial_mi.clear();
    assert!(bad.validate().is_err());
    bad = plan();
    bad.goods[0].label_ids = vec![1, 0];
    assert!(bad.validate().is_err());
    bad.goods[0].label_ids = vec![1, 1];
    assert!(bad.validate().is_err());
    bad = plan();
    bad.goods[0].source = 1;
    assert!(bad.validate().is_err());
    assert!(plan().expand(0).is_err());
}

#[test]
fn segments_use_original_batch_indices() {
    let with = |ranges: &[(u32, u32)]| {
        let mut p = plan();
        let BatchFields::Household(h) = &mut p.batches[0].fields else {
            unreachable!()
        };
        for &(start, stop) in ranges {
            h.money.segments.push(OverrideSegment {
                start,
                stop,
                rule: NumericRule::Constant(literal("25", 0)),
                source: 0,
            });
        }
        p
    };
    for pairs in [
        [(1, 5), (3, 6)],
        [(1, 5), (10, 101)],
        [(20, 30), (1, 5)],
        [(0, 0), (1, 2)],
    ] {
        assert!(with(&pairs).validate().is_err());
    }
    let world = with(&[(3, 8)]).expand(4).unwrap();
    for id in 3..103 {
        let expected = if (6..11).contains(&id) { 2500 } else { 50_000 };
        assert_eq!(world.ledger().states_of(id, 0), [expected, 0, 0]);
    }
}

#[test]
fn matches_direct_construction_and_cash_is_posted_once() {
    let built = plan().expand(3).unwrap();
    let mut direct = World::new(103);
    direct.catalogue_mut().register_good(2, &[0, 2], 4).unwrap();
    let mut kinds = vec![EntityKind::Sink, EntityKind::Bank, EntityKind::Government];
    kinds.extend((3..103).map(|_| EntityKind::Household));
    direct
        .configure(Definition {
            bank_id: 1,
            government_id: 2,
            entity_kinds: kinds,
            precision: 2,
            rate_precision: 6,
            pay_period: 30,
            tax_ratio: (1, 10),
            labels: BTreeMap::new(),
            household_count: 100,
            households: (3..103).map(|id| (id, (3, 50_000))).collect(),
            enterprises: BTreeMap::new(),
            recipes: BTreeMap::new(),
            initial_mi: Basket::from([(2, 125)]),
        })
        .unwrap();
    assert_eq!(
        encode_world(&direct).unwrap(),
        encode_world(&built).unwrap()
    );
    assert_eq!(
        built
            .definition()
            .unwrap()
            .households
            .values()
            .map(|h| h.0)
            .sum::<i64>(),
        300
    );
    assert_eq!(
        (3..103)
            .map(|id| built.ledger().states_of(id, 0)[0])
            .sum::<i64>(),
        5_000_000
    );
}
