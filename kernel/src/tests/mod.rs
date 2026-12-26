use crate::{GoodsCatalogue, Listing, OrderBook, World};
mod catalogue;
mod ledger;
mod market;
mod orders;
mod world;
pub(crate) fn definition() -> crate::world::Definition {
    use crate::world::EntityKind::*;
    crate::world::Definition {
        entity_kinds: vec![Sink, Bank, Government],
        bank_id: 1,
        government_id: 2,
        labels: Default::default(),
        household_count: 0,
        households: Default::default(),
        enterprises: Default::default(),
        recipes: Default::default(),
        precision: 0,
        rate_precision: 6,
        pay_period: 1,
        initial_mi: Default::default(),
        tax_ratio: (0, 1),
    }
}
/// 商品交易夹具中未生产的交易方均为零工资企业，商品初始单价为 1。
pub(crate) fn trading_definition(world: &World) -> crate::world::Definition {
    let mut def = definition();
    for e in 3..world.n_entities() {
        def.entity_kinds.push(crate::world::EntityKind::Enterprise);
        def.enterprises.insert(e, (vec![], 0));
    }
    def.initial_mi = world.catalogue.good_ids().map(|g| (g, 1)).collect();
    def
}
fn sample_world() -> World {
    let mut w = World::new(4);
    w.catalogue_mut()
        .register_good(11, &[30, 10, 30], 0)
        .unwrap(); // 去重 + 排序
    w.catalogue_mut().register_good(2, &[20], 0).unwrap();
    w.catalogue_mut().register_good(3, &[10, 20], 0).unwrap();
    w.configure(trading_definition(&w)).unwrap();
    w.seed_holding(1, 11, 100).unwrap();
    w.seed_holding(1, 3, 5).unwrap();
    w.seed_holding(2, 2, 7).unwrap();
    w.seed_money(1, 1000).unwrap();
    w
}

fn book() -> OrderBook {
    {
        let mut cat = GoodsCatalogue::new();
        for id in 2..=20 {
            cat.register_good(id, &[], 5).unwrap();
        }
        OrderBook::new(cat)
    }
}

/// 测试用：卖方/买方挂出单（只填自己一方，另一方 0）。
fn ask(seller: u32, good: u32, qty: i64, lo: i64, hi: i64, exp: u32) -> Listing {
    Listing {
        good_id: good,
        seller_id: seller,
        buyer_id: 0,
        qty,
        price_min: lo,
        price_max: hi,
        duration: (good == 0).then_some(1),
        deleted_at: exp,
    }
}

fn bid(buyer: u32, good: u32, qty: i64, lo: i64, hi: i64, exp: u32) -> Listing {
    Listing {
        good_id: good,
        seller_id: 0,
        buyer_id: buyer,
        qty,
        price_min: lo,
        price_max: hi,
        duration: (good == 0).then_some(1),
        deleted_at: exp,
    }
}
