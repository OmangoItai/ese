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
    w.configure(super::definition()).unwrap();
    w.catalogue_mut()
        .register_good(u32::MAX, &[u32::MAX], 42)
        .unwrap();
    w.catalogue_mut().register_good(2, &[u32::MAX], 1).unwrap();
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
