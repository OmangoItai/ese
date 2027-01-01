//! Scarf §4–5. All economic quantities are integers on the world's lattice.
//! We keep the common budget denominator until each order is rounded.
use std::cmp::Reverse;
use std::collections::BinaryHeap;

#[derive(Clone, Copy, Default, Debug)]
pub struct Quote {
    pub price: i64,
    pub target: (i128, i128),
    pub qty: i64, // positive for a bid
    pub limit: i64,
    pub price_clip: bool,
    pub limit_clip: bool,
    pub reason: &'static str,
}

pub fn reduced(mut n: i128, mut d: i128) -> (i128, i128) {
    let (mut a, mut b) = (n.abs(), d);
    while b != 0 {
        (a, b) = (b, a % b);
    }
    n /= a;
    d /= a;
    (n, d)
}

fn nearest(n: i128, d: i128) -> i64 {
    let a = n.div_euclid(d);
    let twice = 2 * n.rem_euclid(d);
    (a + i128::from(twice > d || (twice == d && a % 2 != 0))) as i64
}

fn goals(
    family: usize,
    assets: [i64; 3],
    prices: [i64; 3],
    mut sizes: [i128; 3],
) -> ([i128; 3], i128) {
    sizes[(family + 2) % 3] = 0;
    let value =
        |v: [i128; 3]| -> i128 { prices.iter().zip(v).map(|(&p, n)| i128::from(p) * n).sum() };
    let wealth = value(assets.map(i128::from));
    (sizes.map(|s| s * wealth), value(sizes))
}

/// The price half step starts at the previous base, not the last midpoint.
pub fn probe(
    family: usize,
    v: [i64; 3],
    base: &mut [i64; 3],
    signal: [[i64; 3]; 3],
    tick: i64,
    h100: i64,
) -> Result<[Quote; 3], String> {
    let mut price = [0; 3];
    for (i, [avg, demand, supply]) in signal.into_iter().enumerate() {
        let den = if tick % 2 == 0 { 2000 } else { 1000 };
        price[i] = if tick == 1 {
            avg
        } else {
            nearest(
                i128::from(base[i]) * den + i128::from(h100) * i128::from(demand - supply),
                den,
            )
        };
        if price[i] <= 0 {
            return Err("non-positive probe price".into());
        }
    }
    if tick % 2 == 1 {
        *base = price;
    }
    let (g, d) = goals(family, v, price, [10; 3]);
    Ok(std::array::from_fn(|i| {
        let qty = nearest(g[i] - i128::from(v[i]) * d, d);
        Quote {
            price: price[i],
            target: reduced(g[i], d),
            qty,
            limit: price[i],
            reason: if qty == 0 { "zero" } else { "" },
            ..Quote::default()
        }
    }))
}

fn grid(n: i128, d: i128) -> (i64, bool) {
    let cents = nearest(n, 100 * d);
    let clipped = cents.clamp(1, 20000);
    (100 * clipped, cents != clipped)
}

pub fn learn(q: Quote, average: i64, left: i64) -> (i64, bool) {
    let (n, d) = if average < 0 {
        (q.price, 1)
    } else {
        (q.price + average, 2)
    };
    let sign = if left == 0 { 0 } else { q.qty.signum() };
    grid(i128::from(n) * i128::from(50 + sign), d * 50)
}

/// Both positive net demands use the same fraction of available cash.
fn volume(delta: i128, den: i128, free: i128, cost: i128) -> i64 {
    let amount = if delta > 0 && free < cost {
        delta * free / (den * cost)
    } else {
        delta / den
    };
    (amount / 100 * 100) as i64
}

pub fn auction(
    family: usize,
    v: [i64; 3],
    expected: [(i64, bool); 2],
    shock: [i64; 2],
) -> [Quote; 3] {
    let (goal, den) = goals(
        family,
        v,
        [expected[0].0, expected[1].0, 10000],
        [10, 20, 400],
    );
    let net: [_; 3] = std::array::from_fn(|i| goal[i] - i128::from(v[i]) * den);
    let limit: [_; 2] =
        std::array::from_fn(|i| grid(i128::from(expected[i].0) * i128::from(100 + shock[i]), 100));
    let cost = net[0].max(0) * i128::from(limit[0].0) + net[1].max(0) * i128::from(limit[1].0);
    let free = (-net[2]).max(0) * 10000;
    let mut q = [Quote::default(); 3];
    for i in 0..2 {
        let qty = volume(net[i], den, free, cost);
        q[i] = Quote {
            price: expected[i].0,
            price_clip: expected[i].1,
            target: reduced(goal[i], den),
            qty,
            limit: limit[i].0,
            limit_clip: limit[i].1,
            reason: if qty != 0 {
                ""
            } else if net[i] == 0 {
                "zero"
            } else if net[i] > 0 && free == 0 {
                "budget"
            } else {
                "grid"
            },
        };
    }
    q
}

#[derive(Debug, Clone, Copy)]
pub struct Order {
    pub id: i64,
    pub owner: usize, // household index, starting at 0
    pub good: usize,  // A=0, B=1
    pub buy: bool,
    pub qty: i64,
    pub limit: i64,
    pub arrival: u64,
}

/// Each match removes at least one order. The resting order supplies the price.
pub fn match_orders(orders: &[Order]) -> Vec<(usize, usize, i64, i64)> {
    let mut queue: Vec<_> = (0..orders.len()).collect();
    queue.sort_unstable_by_key(|&i| (orders[i].arrival, orders[i].id));
    type Book = BinaryHeap<Reverse<(i64, usize, usize, i64)>>;
    let mut books: [[Book; 2]; 2] = Default::default();
    let mut trades = Vec::new();
    for (rank, i) in queue.into_iter().enumerate() {
        let o = orders[i];
        let mut left = o.qty;
        let other = &mut books[o.good][usize::from(!o.buy)];
        while let Some(&Reverse((p, rank, j, qty))) = other.peek() {
            let price = if o.buy { p } else { -p };
            if (o.buy && price > o.limit) || (!o.buy && price < o.limit) {
                break;
            }
            let matched = left.min(qty);
            let (bid, ask) = if o.buy { (i, j) } else { (j, i) };
            trades.push((bid, ask, matched, price));
            left -= matched;
            other.pop();
            if matched < qty {
                other.push(Reverse((p, rank, j, qty - matched)));
            }
            if left == 0 {
                break;
            }
        }
        if left > 0 {
            let price = if o.buy { -o.limit } else { o.limit };
            books[o.good][usize::from(o.buy)].push(Reverse((price, rank, i, left)));
        }
    }
    trades
}

pub fn average(amount: i128, qty: i64) -> i64 {
    if qty == 0 {
        -1
    } else {
        nearest(amount, i128::from(qty))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn probe_midpoint() {
        let mut base = [0; 3];
        let v = [1_000_000_000, 0, 0];
        let mut signals = [[100_000_000, -1, -1]; 3];
        signals[0][0] *= 2;
        let first = probe(0, v, &mut base, signals, 1, 8).unwrap();
        assert_eq!(first.map(|q| q.qty), [-333333333, 666666667, 0]);
        let next = [[-1, 0, 0], [-1, 166666667, 0], [-1, 0, 166666667]];
        let second = probe(0, v, &mut base, next, 2, 8).unwrap();
        assert_eq!(second.map(|q| q.price), [200000000, 100666667, 99333333]);
        assert_eq!(base, [200000000, 100000000, 100000000]);
    }

    #[test]
    fn lagged_cash_and_joint_budget() {
        let p = [(320000, false), (240000, false)];
        let [ask, bid, _] = auction(0, [100000, 0, 0], p, [0; 2]);
        assert_eq!((ask.target, bid.target), ((40000, 1), (80000, 1)));
        assert_eq!((ask.qty, bid.qty, bid.reason), (-60000, 0, "budget"));
        let next = auction(0, [40000, 0, 1920000], p, [0; 2]);
        assert_eq!(next.map(|q| q.qty), [0, 80000, 0]);
        let cost = 10000 * (300000 + 200000);
        assert_eq!(volume(10000, 1, 250000 * 10000, cost), 5000);
        assert_eq!(grid(150, 1), grid(250, 1));
        assert_eq!(grid(250, 1), (200, false));
        assert_eq!(grid(49, 1), (100, true));
        assert_eq!(grid(2000100, 1), (2000000, true));
    }

    #[test]
    fn price_time_priority_and_separate_books() {
        let ask = Order {
            id: 0,
            owner: 0,
            good: 0,
            buy: false,
            qty: 2,
            limit: 31,
            arrival: 2,
        };
        let bid = Order {
            id: 1,
            owner: 1,
            buy: true,
            qty: 3,
            limit: 33,
            arrival: 3,
            ..ask
        };
        assert_eq!(match_orders(&[ask, bid]), [(1, 0, 2, 31)]);
        assert_eq!(
            match_orders(&[ask, Order { arrival: 1, ..bid }]),
            [(1, 0, 2, 33)]
        );
        assert!(match_orders(&[ask, Order { limit: 30, ..bid }]).is_empty());
        let orders = [
            ask,
            bid,
            Order { id: 2, ..ask },
            Order {
                id: 3,
                good: 1,
                limit: 2,
                ..ask
            },
            Order {
                id: 4,
                qty: 1,
                limit: 30,
                ..ask
            },
        ];
        assert_eq!(match_orders(&orders), [(1, 4, 1, 30), (1, 0, 2, 31)]);
    }
}
