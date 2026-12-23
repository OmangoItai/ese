use super::sample_world;
use crate::GoodsCatalogue;
// ---- 第 1 步：商品目录 ----

#[test]
fn money_id_rejected_in_catalogue() {
    let mut c = GoodsCatalogue::new();
    assert!(c.register_good(0, &[], 0).is_err());
    assert!(c.register_good(1u32, &[], 0).is_err());
}

#[test]
fn sparse_good_ids_are_allowed() {
    let mut c = GoodsCatalogue::new();
    c.register_good(11, &[], 0).unwrap();
    c.register_good(3, &[], 0).unwrap();
    c.register_good(2, &[], 0).unwrap();
}

#[test]
fn labels_sorted_and_deduped() {
    let mut c = GoodsCatalogue::new();
    c.register_good(11, &[30, 10, 30, 20], 0).unwrap();
    assert_eq!(c.labels_of(11), &[10, 20, 30]);
}

#[test]
fn reverse_index_is_sorted_and_complete() {
    let w = sample_world();
    assert_eq!(w.catalogue.goods_with_label(10), &[3, 11]);
    assert_eq!(w.catalogue.goods_with_label(20), &[2, 3]);
    assert_eq!(w.catalogue.goods_with_label(30), &[11]);
    assert_eq!(w.catalogue.goods_with_label(999), &[] as &[u32]);
}

#[test]
fn unknown_good_queries_return_empty() {
    let w = sample_world();
    assert_eq!(w.catalogue.labels_of(0), &[] as &[u32], "货币无标签");
    assert_eq!(w.catalogue.labels_of(99), &[] as &[u32]);
    assert!(!w.catalogue.is_registered(0));
    assert!(!w.catalogue.is_registered(4));
    assert!(w.catalogue.is_registered(3));
}
