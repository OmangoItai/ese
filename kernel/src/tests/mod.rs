use crate::{GoodsCatalogue, Listing, OrderBook, World};
mod catalogue;
mod ledger;
mod market;
mod orders;
mod world;
fn sample_world() -> World {
    let mut w = World::new(4);
    w.catalogue_mut()
        .register_good(11, &[30, 10, 30], 0)
        .unwrap(); // 去重 + 排序
    w.catalogue_mut().register_good(2, &[20], 0).unwrap();
    w.catalogue_mut().register_good(3, &[10, 20], 0).unwrap();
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
        listed_until: exp,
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
        listed_until: exp,
    }
}
