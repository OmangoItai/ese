use super::sample_world;
use crate::{decode_world, encode_world, Cell, Ledger, World, HOLD, MONEY_GOOD_ID, SINK_ENTITY_ID};
#[test]
fn world_roundtrip_is_stable() {
    let mut w = sample_world();

    w.ledger_mut().apply(Ledger::t2_fill(1, 11, 30)).unwrap();
    w.ledger_mut().apply(Ledger::t2_fill(1, 11, 10)).unwrap();
    let b1 = encode_world(&w).unwrap();
    let w2 = decode_world(&b1).unwrap();
    let b2 = encode_world(&w2).unwrap();
    assert_eq!(b1, b2, "world 编解码必须逐字节稳定");
    assert_eq!(w2.catalogue.goods_with_label(20), &[2, 3]);
    assert_eq!(w2.ledger.holdings(1), vec![(3, 5), (11u32, 60i64)]);
    assert_eq!(w2.ledger.states_of(1, 11), [60, 0, 0]);
    assert_eq!(w2.ledger.total_in_transit(11), 40);
    assert_eq!(w2.ledger.balance(Cell::new(1, MONEY_GOOD_ID, HOLD)), 1000);
}

#[test]
fn old_world_magic_rejected() {
    let mut b = encode_world(&sample_world()).unwrap();
    b[0..8].copy_from_slice(b"ESEWRLD1");
    assert!(decode_world(&b).is_err());
}

#[test]
fn wrong_version_rejected() {
    let mut b = encode_world(&sample_world()).unwrap();
    // version 在 magic 之后
    b[8..12].copy_from_slice(&999u32.to_le_bytes());
    assert!(decode_world(&b).is_err());
}

#[test]
fn truncated_world_rejected() {
    let b = encode_world(&sample_world()).unwrap();
    assert!(decode_world(&b[..b.len() - 1]).is_err());
}

#[test]
fn world_with_negative_hold_rejected() {
    // 手工构造一个带负 hold 的世界：装载层就该拒绝
    let mut w2 = World::new(3);
    w2.catalogue_mut().register_good(11, &[], 0).unwrap();
    assert!(w2.ledger_mut().set_balance(1, 11, [-5, 0, 0]).is_err());

    assert!(w2
        .ledger_mut()
        .set_balance(SINK_ENTITY_ID, 11, [0, 0, -5])
        .is_err());
}

#[test]
fn sparse_world_roundtrip_keeps_delivery_duration() {
    let mut w = World::new(3);
    w.catalogue_mut()
        .register_good(u32::MAX, &[u32::MAX], 42)
        .unwrap();
    w.catalogue_mut().register_good(2, &[u32::MAX], 1).unwrap();
    w.configure(super::trading_definition(&w)).unwrap();
    let bytes = encode_world(&w).unwrap();
    let restored = decode_world(&bytes).unwrap();
    assert_eq!(
        restored.catalogue.goods_with_label(u32::MAX),
        &[2, u32::MAX]
    );
    assert_eq!(restored.catalogue.delivery_duration(u32::MAX), Ok(42));
    assert_eq!(encode_world(&restored).unwrap(), bytes);
}

#[test]
fn incomplete_definition_cannot_be_encoded() {
    let mut world = World::new(3);
    assert!(encode_world(&world).is_err());
    let mut invalid = super::definition();
    invalid.pay_period = 0;
    assert!(world.configure(invalid).is_err());
    assert!(encode_world(&world).is_err());
    world.configure(super::definition()).unwrap();
    assert!(encode_world(&world).is_ok());
}

#[test]
fn preflight_checks_counts_and_lengths_before_allocation() {
    use crate::world::{encoded_size, load_world_checked, preflight, Preflight};
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("valid.bin");
    let w = sample_world();
    let bytes = encode_world(&w).unwrap();
    assert_eq!(encoded_size(&w).unwrap(), bytes.len() as u64);
    std::fs::write(&path, &bytes).unwrap();
    let expected = Preflight {
        file_bytes: bytes.len() as u64,
        entities: 4,
        goods: 3,
        holdings: 4,
    };
    assert_eq!(preflight(&path).unwrap(), expected);
    let loaded = load_world_checked(&path, |p| {
        assert_eq!(*p, expected);
        Ok(())
    })
    .unwrap();
    assert_eq!(bytes, encode_world(&loaded).unwrap());
    let error =
        load_world_checked(&path, |_| Err("RESOURCE_CONFIRMATION_REQUIRED".into())).unwrap_err();
    assert_eq!(error, "RESOURCE_CONFIRMATION_REQUIRED");

    // 主体数、商品数或首个商品的标签数被损坏，不能触发大分配。
    for offset in [12, 16, 28] {
        let mut bad = bytes.clone();
        bad[offset..offset + 4].copy_from_slice(&u32::MAX.to_le_bytes());
        std::fs::write(&path, &bad).unwrap();
        assert!(load_world_checked(&path, |_| panic!("预检未拦截非法计数")).is_err());
        assert!(decode_world(&bad).is_err());
    }
    std::fs::write(&path, &bytes[..bytes.len() - 1]).unwrap();
    assert!(preflight(&path).is_err());
}

#[test]
fn loaded_initial_world_rejects_in_transit_ledger() {
    let mut world = sample_world();
    world.ledger_mut().apply(Ledger::t2_fill(1, 11, 3)).unwrap();
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("initial.bin");
    std::fs::write(&path, encode_world(&world).unwrap()).unwrap();
    assert!(crate::world::load_world_checked(&path, |_| Ok(())).is_err());
}

#[test]
fn non_sink_initial_entries_must_be_positive_holdings() {
    let mut w = World::new(3);
    w.configure(super::definition()).unwrap();
    w.seed_money(1, 10).unwrap();
    let valid = encode_world(&w).unwrap();
    // 无商品段。首条账格在头部、行数、行 ID、条目数和现金商品 ID 之后。
    let balance = 20 + 4 + 8 + 4;
    for values in [[0i64, 0, 0], [-1, 0, 0], [10, 1, 0], [10, 0, 1]] {
        let mut bad = valid.clone();
        for (i, value) in values.into_iter().enumerate() {
            let start = balance + i * 8;
            bad[start..start + 8].copy_from_slice(&value.to_le_bytes());
        }
        assert!(decode_world(&bad).is_err());
    }
}

#[test]
fn duplicate_ids_are_not_collapsed_by_json_decode() {
    let world = sample_world();
    let definition = serde_json::to_string(world.definition().unwrap()).unwrap();
    let bad = definition.replace(r#""initial_mi":{"2":1,"#, r#""initial_mi":{"2":9,"2":1,"#);
    assert!(serde_json::from_str::<crate::Definition>(&bad)
        .unwrap_err()
        .to_string()
        .contains("重复 ID"));
}

#[test]
fn duplicate_recipe_input_or_output_is_rejected_when_loading_a_file() {
    let mut world = World::new(3);
    for id in [2, 3] {
        world.catalogue_mut().register_good(id, &[], 0).unwrap();
    }
    let mut def = super::trading_definition(&world);
    def.recipes
        .insert(0, ([(2, 10)].into(), [(3, 5)].into(), 0, 0));
    world.configure(def).unwrap();
    let bytes = encode_world(&world).unwrap();
    let json = serde_json::to_string(world.definition().unwrap()).unwrap();
    let header = &bytes[..bytes.len() - json.len() - 8];
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("dup-recipe.bin");
    for (needle, duplicate) in [
        (r#"{"2":10}"#, r#"{"2":1,"2":10}"#),
        (r#"{"3":5}"#, r#"{"3":1,"3":5}"#),
    ] {
        let bad = json.replace(needle, duplicate);
        let length = (bad.len() as u64).to_le_bytes();
        std::fs::write(&path, [header, &length, bad.as_bytes()].concat()).unwrap();
        let err = crate::world::load_world_checked(&path, |_| Ok(())).unwrap_err();
        assert!(err.contains("重复 ID"), "{err}");
    }
}
