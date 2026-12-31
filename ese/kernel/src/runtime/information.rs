//! 只在成功成交时记流量。估值保留加权分子，窗口汇总后才舍入。
use super::noise::{amplitude, Noise, MARKET};
use super::{invalid, KernelResult, Map, Proposal, State};

// 固定阶段编号，使两个并行分支的完成顺序不参与随机坐标。
const DUE: usize = 0;
const DEFAULT: usize = 1;
const RELEASE: usize = 2;
const LOAN: usize = 3;
const LABOR: usize = 4;
const GOODS: usize = 5;
const BOOK: u16 = 6;
use serde::{Deserialize, Serialize};
use std::{collections::VecDeque, sync::Arc};

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub(super) struct Flow {
    volume: i128,
    trades: i128,
    weighted: i128,
    low: Option<i64>,
    high: Option<i64>,
    turnover: i128,
    duration: i128,
    due: i128,
    unpaid: i128,
    defaults: i128,
    layoffs: i128,
}

fn add(total: &mut i128, amount: i128) -> KernelResult<()> {
    *total = total.checked_add(amount).ok_or("行情累计溢出")?;
    Ok(())
}

impl Flow {
    fn merge(&mut self, f: &Self) -> KernelResult<()> {
        add(&mut self.volume, f.volume)?;
        add(&mut self.trades, f.trades)?;
        add(&mut self.weighted, f.weighted)?;
        add(&mut self.turnover, f.turnover)?;
        add(&mut self.duration, f.duration)?;
        add(&mut self.due, f.due)?;
        add(&mut self.unpaid, f.unpaid)?;
        add(&mut self.defaults, f.defaults)?;
        add(&mut self.layoffs, f.layoffs)?;
        self.low = self.low.into_iter().chain(f.low).min();
        self.high = self.high.max(f.high);
        Ok(())
    }

    fn average(&self) -> KernelResult<Option<i64>> {
        if self.volume <= 0 {
            return Ok(None);
        }
        i64::try_from(crate::fixed::round_even(self.weighted, self.volume))
            .map(Some)
            .map_err(|_| invalid("行情均值溢出"))
    }

    fn term(&self) -> Option<(i128, i128)> {
        if self.volume <= 0 || self.duration <= 0 {
            return None;
        }
        let (mut a, mut b) = (self.duration, self.volume);
        while b != 0 {
            (a, b) = (b, a % b);
        }
        Some((self.duration / a, self.volume / a))
    }
}

// 每轮只保留有流量的标的。0、1 与业务层相同，分别代表借贷和雇佣。
type Flows = Map<u32, Flow>;
pub(super) type History = VecDeque<Arc<Flows>>;
type Sample = Map<u32, [i128; 2]>;

#[derive(Clone, Default)]
pub(super) struct Window {
    totals: Flows,
    extrema: Map<u32, Extremes>,
}
#[derive(Clone, Default)]
struct Extremes {
    low: VecDeque<(u32, i64)>,
    high: VecDeque<(u32, i64)>,
}

impl Window {
    fn insert(&mut self, t: u32, round: &Flows) -> KernelResult<()> {
        for (&g, f) in round {
            self.totals.entry(g).or_default().merge(f)?;
            if let (Some(lo), Some(hi)) = (f.low, f.high) {
                let ext = self.extrema.entry(g).or_default();
                while ext.low.back().is_some_and(|&(_, p)| p >= lo) {
                    ext.low.pop_back();
                }
                while ext.high.back().is_some_and(|&(_, p)| p <= hi) {
                    ext.high.pop_back();
                }
                ext.low.push_back((t, lo));
                ext.high.push_back((t, hi));
            }
        }
        Ok(())
    }

    fn expire(&mut self, t: u32, round: &Flows) -> KernelResult<()> {
        for (&g, old) in round {
            let sum = self.totals.get_mut(&g).ok_or("行情窗口缺少移出项")?;
            sum.volume = sum.volume.checked_sub(old.volume).ok_or("行情移出溢出")?;
            sum.trades = sum.trades.checked_sub(old.trades).ok_or("行情移出溢出")?;
            sum.weighted = sum
                .weighted
                .checked_sub(old.weighted)
                .ok_or("行情移出溢出")?;
            sum.turnover = sum
                .turnover
                .checked_sub(old.turnover)
                .ok_or("行情移出溢出")?;
            sum.duration = sum
                .duration
                .checked_sub(old.duration)
                .ok_or("行情移出溢出")?;
            sum.due = sum.due.checked_sub(old.due).ok_or("行情移出溢出")?;
            sum.unpaid = sum.unpaid.checked_sub(old.unpaid).ok_or("行情移出溢出")?;
            sum.defaults = sum
                .defaults
                .checked_sub(old.defaults)
                .ok_or("行情移出溢出")?;
            sum.layoffs = sum.layoffs.checked_sub(old.layoffs).ok_or("行情移出溢出")?;
            if let Some(ext) = self.extrema.get_mut(&g) {
                for q in [&mut ext.low, &mut ext.high] {
                    if q.front().is_some_and(|&(u, _)| u == t) {
                        q.pop_front();
                    }
                }
                sum.low = ext.low.front().map(|&(_, p)| p);
                sum.high = ext.high.front().map(|&(_, p)| p);
                if ext.low.is_empty() {
                    self.extrema.remove(&g);
                }
            }
            if *sum == Flow::default() {
                self.totals.remove(&g);
            }
        }
        Ok(())
    }
}

#[derive(Clone, Default)]
pub(super) struct Working {
    flows: Flows,
    counters: [u64; 6],
    before: Sample,
    after: Sample,
}

macro_rules! quote {
    ($name:ident, $avg:ident, $high:ident, $low:ident, $($field:ident : $ty:ty),+) => {
        #[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
        struct $name {
            volume: Option<i128>,
            trades: Option<i128>,
            demand: Option<i128>,
            supply: Option<i128>,
            unfilled_demand: Option<i128>,
            unfilled_supply: Option<i128>,
            $avg: Option<i64>,
            $high: Option<i64>,
            $low: Option<i64>,
            $($field: Option<$ty>,)+
        }
        impl $name {
            fn publish(
                g: u32,
                f: &Flow,
                data: &Working,
                allocate_mode: bool,
            ) -> KernelResult<Self> {
                let sizes = |sample: &Sample, side: usize| {
                    (!allocate_mode).then(|| sample.get(&g).map_or(0, |v| v[side]))
                };
                Ok(Self {
                    volume: Some(f.volume),
                    trades: Some(f.trades),
                    demand: sizes(&data.before,0),
                    supply: sizes(&data.before,1),
                    unfilled_demand: sizes(&data.after,0),
                    unfilled_supply: sizes(&data.after,1),
                    $avg: f.average()?,
                    $high: f.high,
                    $low: f.low,
                    ..Default::default()
                })
            }
        }
    };
}
quote!(Goods, price_avg, price_high, price_low, turnover: i128);
quote!(Loans, rate_avg, rate_high, rate_low, duration_avg: (i128,i128), due_amount: i128, default_amount: i128, defaults: i128);
quote!(Labor, wage_avg, wage_high, wage_low, layoffs: i128);

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub(crate) struct Market {
    goods: Map<u32, Goods>,
    loans: Loans,
    labor: Labor,
}

impl Market {
    pub(super) fn initial(prices: &Map<u32, i64>) -> Self {
        let goods = prices
            .iter()
            .map(|(&g, &p)| {
                (
                    g,
                    Goods {
                        price_avg: Some(p),
                        ..Default::default()
                    },
                )
            })
            .collect();
        Self {
            goods,
            ..Default::default()
        }
    }

    fn prices(&self) -> Map<u32, i64> {
        self.goods
            .iter()
            .filter_map(|(&g, v)| v.price_avg.map(|p| (g, p)))
            .collect()
    }
}

impl State {
    pub(crate) fn configure_information(
        &mut self,
        mi_period: u32,
        mi_noise: &str,
        gi_noise: &str,
    ) -> KernelResult<()> {
        if mi_period == 0 {
            return Err(invalid("mi_period 必须为正 u32"));
        }
        let (mi, gi) = (
            amplitude(mi_noise).map_err(|e| format!("mi_noise: {e}"))?,
            amplitude(gi_noise).map_err(|e| format!("gi_noise: {e}"))?,
        );
        self.mi_noise = mi;
        self.gi_noise = gi;
        self.mi_period = mi_period;
        Ok(())
    }

    pub(crate) fn market_info(&self) -> &Market {
        &self.market
    }

    pub(super) fn validate_market(&self, control: bool) -> KernelResult<()> {
        let initial = &self.business.definition.initial_mi;
        if self.mi_period == 0
            || self.mi_noise > 1_000_000
            || self.gi_noise > 1_000_000
            || self.history.len() != self.mi_period.min(self.tick - 1) as usize
            || self.market.goods.keys().ne(initial.keys())
            || (!control && self.market.prices() != self.mi)
            || (!control && self.tick == 1 && *self.market != Market::initial(initial))
        {
            return Err(invalid("行情窗口或发布读数无效"));
        }
        for round in &self.history {
            for (&id, f) in round.iter() {
                if (id > 1 && !initial.contains_key(&id))
                    || f.volume < 0
                    || f.trades < 0
                    || (f.volume == 0) != (f.trades == 0)
                    || f.volume < f.trades
                    || (f.volume > 0) != f.low.is_some()
                    || f.low.is_some() != f.high.is_some()
                    || f.low > f.high
                    || f.duration < 0
                    || f.due < 0
                    || f.unpaid < 0
                    || (self.mi_noise == 0 && f.unpaid > f.due)
                    || f.defaults < 0
                    || f.layoffs < 0
                    || f.turnover < 0
                {
                    return Err(invalid("行情逐轮贡献无效"));
                }
            }
        }
        Ok(())
    }

    pub(super) fn sample_book(&mut self, after: bool) -> KernelResult<()> {
        // 登记、出池与扣量时维护原始量。两次采样分别取值，保留按标的、
        // 先买后卖的随机序号；不得把加噪后的量写回活动订单池。
        let mut sizes = self.book.sizes().clone();
        if self.mi_noise > 0 {
            let noise = Noise::new(
                self.seed,
                self.tick,
                MARKET,
                BOOK + u16::from(after),
                self.mi_noise,
            );
            let mut seq = 0;
            for value in sizes.values_mut().flatten() {
                *value = noise.wide(*value, &mut seq)?;
            }
        }
        if after {
            self.working.after = sizes;
        } else {
            self.working.before = sizes;
        }
        Ok(())
    }

    fn sample_mi(&mut self, stage: usize, value: i64) -> KernelResult<i64> {
        Noise::new(self.seed, self.tick, MARKET, stage as u16, self.mi_noise)
            .value(value, &mut self.working.counters[stage])
    }

    pub(super) fn record_fill(&mut self, fill: &Proposal, gross: i64) -> KernelResult<()> {
        let id = fill.good_id;
        let price = if id == 1 {
            self.business.definition.enterprises[&fill.buyer_id].1
        } else {
            fill.price
        };
        let stage = match id {
            0 => LOAN,
            1 => LABOR,
            _ => GOODS,
        };
        let qty = i128::from(self.sample_mi(stage, fill.qty)?.max(1));
        let price = self.sample_mi(stage, price)?;
        let gross = if id >= 2 {
            self.sample_mi(stage, gross)?
        } else {
            0
        };
        self.working.flows.entry(id).or_default().merge(&Flow {
            volume: qty,
            trades: 1,
            weighted: qty * i128::from(price),
            low: Some(price),
            high: Some(price),
            turnover: gross.into(),
            duration: qty * i128::from(fill.duration.unwrap_or(0)),
            ..Default::default()
        })
    }

    pub(super) fn record_due(&mut self, amounts: Vec<i64>) -> KernelResult<()> {
        for value in amounts {
            let value = self.sample_mi(DUE, value)?;
            add(
                &mut self.working.flows.entry(0).or_default().due,
                value.into(),
            )?;
        }
        Ok(())
    }

    pub(super) fn record_default(&mut self, amount: i64) -> KernelResult<()> {
        let amount = self.sample_mi(DEFAULT, amount)?;
        let loan = self.working.flows.entry(0).or_default();
        add(&mut loan.unpaid, amount.into())?;
        add(&mut loan.defaults, 1)
    }

    pub(super) fn record_release(&mut self, n: i64) -> KernelResult<()> {
        if n > 0 {
            let n = self.sample_mi(RELEASE, n)?;
            add(
                &mut self.working.flows.entry(1).or_default().layoffs,
                n.into(),
            )?;
        }
        Ok(())
    }

    pub(super) fn restore_window(&mut self) -> KernelResult<()> {
        let start = self
            .tick
            .checked_sub(u32::try_from(self.history.len()).map_err(invalid)?)
            .ok_or("行情窗口长度无效")?;
        self.window = Window::default();
        for (t, round) in (start..).zip(&self.history) {
            self.window.insert(t, round)?;
        }
        Ok(())
    }

    pub(super) fn publish_market(&mut self) -> KernelResult<()> {
        let mut data = std::mem::take(&mut self.working);
        if self.mi_period == 0 {
            return Err(invalid("mi_period 必须为正"));
        }
        if self.history.len() >= self.mi_period as usize {
            let old = self.history.pop_front().unwrap();
            self.window.expire(
                self.tick
                    .checked_sub(self.mi_period)
                    .ok_or("行情窗口轮次无效")?,
                &old,
            )?;
        }
        self.window.insert(self.tick, &data.flows)?;
        self.history
            .push_back(Arc::new(std::mem::take(&mut data.flows)));
        let empty = Flow::default();
        let flow = |g| self.window.totals.get(&g).unwrap_or(&empty);
        let mut market = Market::default();
        for &g in self.business.definition.initial_mi.keys() {
            let f = flow(g);
            let mut quote = Goods::publish(g, f, &data, self.is_allocate())?;
            quote.turnover = Some(f.turnover);
            market.goods.insert(g, quote);
        }
        let f = flow(0);
        market.loans = Loans::publish(0, f, &data, self.is_allocate())?;
        market.loans.duration_avg = f.term();
        market.loans.due_amount = Some(f.due);
        market.loans.default_amount = Some(f.unpaid);
        market.loans.defaults = Some(f.defaults);
        let f = flow(1);
        market.labor = Labor::publish(1, f, &data, self.is_allocate())?;
        market.labor.layoffs = Some(f.layoffs);
        self.mi = market.prices();
        self.market = Arc::new(market);
        Ok(())
    }
}

#[cfg(test)]
mod book_tests {
    use super::*;
    use crate::runtime::{allocations::measure, tests::Bank};
    use crate::{Listing, World};

    fn sampled_orders(n: u32) {
        let mut world = World::new(5);
        for id in [2, 3] {
            world.catalogue_mut().register_good(id, &[], 1).unwrap();
        }
        world
            .configure(crate::tests::trading_definition(&world))
            .unwrap();
        let mut state = State::new(&world, 42, "1".into(), &Bank::default()).unwrap();
        state.set_output(false, false);
        for i in 0..n {
            state
                .book
                .insert_open(
                    Listing {
                        seller_id: if i % 2 == 0 { 3 } else { 0 },
                        buyer_id: if i % 2 == 1 { 4 } else { 0 },
                        good_id: 2 + (i / 2) % 2,
                        qty: i64::from(i + 101),
                        price_min: 1,
                        price_max: 5,
                        deleted_at: 101,
                        duration: None,
                    },
                    1,
                )
                .unwrap();
        }
        let check = |s: &mut State, after: bool| {
            let mut raw = Sample::new();
            for o in s.book.open_orders() {
                raw.entry(o.good_id).or_default()[usize::from(o.buyer_id == 0)] +=
                    i128::from(o.qty);
            }
            for amp in [0, 50_000] {
                s.mi_noise = amp;
                let mut expected = raw.clone();
                let noise = Noise::new(42, 1, MARKET, if after { 7 } else { 6 }, amp);
                let mut seq = 0;
                for v in expected.values_mut().flatten() {
                    *v = noise.wide(*v, &mut seq).unwrap();
                }
                let t = std::time::Instant::now();
                let (_, count, bytes) = measure(|| s.sample_book(after).unwrap());
                let elapsed = t.elapsed();
                let actual = if after {
                    &s.working.after
                } else {
                    &s.working.before
                };
                assert_eq!(actual, &expected);
                assert_eq!(s.book.sizes(), &raw);
                if n >= 100_000 {
                    println!("orders={} copied_keys={} amp={amp} after={after} sample={elapsed:?} allocations={count} bytes={bytes}",
                        s.book.len(), actual.len());
                }
            }
        };
        check(&mut state, false);
        state.book.commit_reserve(0, 51);
        state.book.commit_reserve(1, 0);
        state.book.remove_open(2).unwrap();
        state.book.commit_reserve(3, 104);
        check(&mut state, true);
        state.book.discard_open_of(3);
        check(&mut state, true);
        state.book.discard_open();
        assert_eq!(state.book.expire_count(101), 0);
        check(&mut state, true);
    }

    #[test]
    fn order_pool_supply_and_noise_match_rescan() {
        sampled_orders(512);
    }

    #[test]
    #[ignore = "R4.1 挂单采样专项，单进程 Release 下运行"]
    fn benchmark_order_pool_sampling() {
        sampled_orders(100_000);
        sampled_orders(1_000_000);
    }
}
