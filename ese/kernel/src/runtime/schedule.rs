//! 按绝对执行轮次稀疏存储。相同版本的策略视图共享主体索引。
use super::{invalid, Instruction, KernelResult, Map, Queue, State, TickQueues};
use crate::Listing;
use serde::{Deserialize, Serialize};
use std::sync::Arc;
pub(crate) mod plan;

#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Requests {
    pub(super) listings: Vec<Listing>,
    pub(super) cancels: Vec<(u32, u64)>,
}

#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(transparent)]
struct Timeline<T> {
    batches: Arc<Map<u32, Arc<T>>>,
    #[serde(skip)]
    owners: Arc<std::sync::OnceLock<plan::Owners>>,
}

impl<T: Clone + Default> Timeline<T> {
    fn invalidate(&mut self) {
        if self.owners.get().is_some() || Arc::strong_count(&self.owners) > 1 {
            self.owners = Arc::default();
        }
    }

    fn at_mut(&mut self, tick: u32) -> &mut T {
        self.invalidate();
        Arc::make_mut(Arc::make_mut(&mut self.batches).entry(tick).or_default())
    }

    fn take(&mut self, tick: u32) -> T {
        if !self.batches.contains_key(&tick) {
            return T::default();
        }
        self.invalidate();
        let batch = Arc::make_mut(&mut self.batches).remove(&tick).unwrap();
        Arc::unwrap_or_clone(batch)
    }
}

impl<T: Clone> Timeline<Vec<T>> {
    fn discard_where(&mut self, remove: impl Fn(&T) -> bool) {
        self.invalidate();
        Arc::make_mut(&mut self.batches).retain(|_, batch| {
            if batch.iter().any(&remove) {
                Arc::make_mut(batch).retain(|row| !remove(row));
            }
            !batch.is_empty()
        });
    }
}

// 撤单只指向已登记的 ID。独立保存两条时间线，清空申报不访问未来新单。
#[derive(Clone, Default)]
struct RequestSchedule {
    listings: Timeline<Vec<Listing>>,
    cancels: Timeline<Vec<(u32, u64)>>,
}

// v9 同轮两组相邻。只在写档时按轮次合并有序批次，不复制请求。
impl Serialize for RequestSchedule {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        use serde::ser::SerializeMap;
        #[derive(Serialize)]
        struct Batch<'a> {
            listings: &'a [Listing],
            cancels: &'a [(u32, u64)],
        }
        let mut map = serializer.serialize_map(None)?;
        let mut listings = self.listings.batches.iter().peekable();
        let mut cancels = self.cancels.batches.iter().peekable();
        loop {
            let a = listings.peek().map(|(&t, _)| t);
            let b = cancels.peek().map(|(&t, _)| t);
            let Some(t) = a.into_iter().chain(b).min() else {
                break;
            };
            let batch = Batch {
                listings: if a == Some(t) {
                    listings.next().unwrap().1
                } else {
                    &[]
                },
                cancels: if b == Some(t) {
                    cancels.next().unwrap().1
                } else {
                    &[]
                },
            };
            map.serialize_entry(&t, &batch)?;
        }
        map.end()
    }
}

impl<'de> Deserialize<'de> for RequestSchedule {
    fn deserialize<D: serde::Deserializer<'de>>(decoder: D) -> Result<Self, D::Error> {
        let mut requests = Self::default();
        for (t, batch) in Map::<u32, Requests>::deserialize(decoder)? {
            if batch.listings.is_empty() && batch.cancels.is_empty() {
                return Err(serde::de::Error::custom("存档挂撤单排程无效"));
            }
            if !batch.listings.is_empty() {
                *requests.listings.at_mut(t) = batch.listings;
            }
            if !batch.cancels.is_empty() {
                *requests.cancels.at_mut(t) = batch.cancels;
            }
        }
        Ok(requests)
    }
}

#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Schedule {
    queues: Timeline<TickQueues>,
    requests: RequestSchedule,
}

impl Schedule {
    // 继承后双方可能已分属不同作用域。仅核对静态资格，不按当前域重新授权。
    pub(super) fn validate_snapshot(&self, state: &State) -> KernelResult<()> {
        for (&tick, batch) in self.queues.batches.iter() {
            if tick < state.tick || batch.is_empty() {
                return Err(invalid("存档排程轮次或队列无效"));
            }
            for (kind, rows) in [
                (Queue::Loans, &batch.loans),
                (Queue::Goods, &batch.goods),
                (Queue::Employment, &batch.employment),
            ] {
                for &row in rows {
                    if !kind.accepts(row.good_id) || (row.good_id != 0 && row.duration.is_some()) {
                        return Err(invalid("存档拟成交类别或期限无效"));
                    }
                    let mut checked = row;
                    state.validate_direct(&mut checked, tick)?;
                    if checked.price != row.price {
                        return Err(invalid("存档雇佣价格与企业工资不符"));
                    }
                }
            }
            for &(entity_id, count) in &batch.layoffs {
                state.validate_instruction(tick, &mut Instruction::Layoff { entity_id, count })?;
            }
            for &(entity_id, recipe, batches) in &batch.production {
                state.validate_instruction(
                    tick,
                    &mut Instruction::Production {
                        entity_id,
                        recipe,
                        batches,
                    },
                )?;
            }
        }
        let count = state.ledger.n_entities();
        for (&tick, batch) in self.requests.listings.batches.iter() {
            if tick < state.tick {
                return Err(invalid("存档挂撤单排程无效"));
            }
            for &listing in batch.iter() {
                if listing.seller_id.max(listing.buyer_id) >= count {
                    return Err(invalid("存档预定挂单主体无效"));
                }
                state.validate_instruction(tick, &mut Instruction::Order(listing))?;
            }
        }
        for (&tick, batch) in self.requests.cancels.batches.iter() {
            if tick < state.tick {
                return Err(invalid("存档挂撤单排程无效"));
            }
            // 原挂单可能在预定撤单前已成交、过期或撤销，此时保留请求，到期按原规则处理。
            for &(entity, id) in batch.iter() {
                if !(1..count).contains(&entity)
                    || state.business.bankrupt.contains(&entity)
                    || id >= state.book.next_id()
                    || (state.book.get(id).is_some() && !state.owns_listing(entity, id))
                {
                    return Err(invalid("存档预定撤单主体或订单无效"));
                }
            }
        }
        Ok(())
    }

    pub(super) fn queues_mut(&mut self, tick: u32) -> &mut TickQueues {
        self.queues.at_mut(tick)
    }

    pub(super) fn take_requests(&mut self, tick: u32) -> Requests {
        Requests {
            cancels: self.requests.cancels.take(tick),
            listings: self.requests.listings.take(tick),
        }
    }

    pub(super) fn take(&mut self, tick: u32) -> (TickQueues, Requests) {
        (self.queues.take(tick), self.take_requests(tick))
    }

    // 破产或按域清空时只复制实际受影响的批次，保留其余队列顺序及共享。
    pub(super) fn discard_entities(&mut self, remove: impl Fn(u32) -> bool) {
        self.queues.invalidate();
        let involved = |f: &super::Proposal| remove(f.seller_id) || remove(f.buyer_id);
        Arc::make_mut(&mut self.queues.batches).retain(|_, batch| {
            if batch
                .loans
                .iter()
                .chain(&batch.goods)
                .chain(&batch.employment)
                .any(involved)
                || batch.production.iter().any(|v| remove(v.0))
                || batch.layoffs.iter().any(|v| remove(v.0))
            {
                let q = Arc::make_mut(batch);
                for rows in [&mut q.loans, &mut q.goods, &mut q.employment] {
                    rows.retain(|f| !involved(f));
                }
                q.production.retain(|v| !remove(v.0));
                q.layoffs.retain(|v| !remove(v.0));
            }
            !batch.is_empty()
        });
        self.discard_request_entities(remove);
    }

    pub(super) fn discard_request_entities(&mut self, remove: impl Fn(u32) -> bool) {
        self.requests
            .listings
            .discard_where(|l| remove(l.seller_id.max(l.buyer_id)));
        self.requests.cancels.discard_where(|&(e, _)| remove(e));
    }

    pub(super) fn discard_cancels(&mut self) {
        if !self.requests.cancels.batches.is_empty() {
            self.requests.cancels = Timeline::default();
        }
    }

    pub(super) fn discard_requests(&mut self) {
        self.requests = RequestSchedule::default();
    }

    pub(super) fn discard_queues(&mut self) {
        self.queues = Timeline::default();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::Proposal;
    use crate::runtime::{tests::Bank, State};
    use std::{hint::black_box, time::Instant};

    #[test]
    fn allocate_requests_expire_and_clear_between_independent_calls_and_reloads() {
        let mut world = crate::World::new(5);
        world.catalogue_mut().register_good(2, &[], 0).unwrap();
        world
            .configure(crate::tests::trading_definition(&world))
            .unwrap();
        let mut bank = Bank {
            allocate_mode: true,
            intervals: Some((3, 5)),
            ..Default::default()
        };
        let mut state = State::new(&world, 1, "1".into(), &bank).unwrap();
        for (tick, deleted_at) in [(1, 3), (2, 9), (4, 9), (7, 10)] {
            state.schedule.requests.listings.at_mut(tick).push(Listing {
                seller_id: 3,
                buyer_id: 0,
                good_id: 2,
                qty: 100,
                price_min: 0,
                price_max: 0,
                deleted_at,
                duration: None,
            });
        }
        for (i, count) in [1, 2, 1, 2, 2, 0, 1, 1, 1, 0].into_iter().enumerate() {
            let t = i as u32 + 1;
            bank.clear_orders = t == 6;
            let (next, report) = state.advance(&bank).unwrap();
            assert_eq!(report.expired, usize::from(matches!(t, 3 | 10)));
            assert_eq!(next.book.expiry_len(), count);
            assert_eq!(next.next_decision.as_ref(), &[1 + 3 * t.div_ceil(3)]);
            assert_eq!(next.next_allocation, Some(1 + 5 * t.div_ceil(5)));
            if t == 7 {
                assert_eq!(next.book.open_orders()[0].order_id, 3);
            }
            let bytes = next.snapshot().unwrap();
            state = State::restore(&bytes, "1", &bank).unwrap();
            assert_eq!(state.snapshot().unwrap(), bytes);
        }
    }

    #[test]
    fn cp1_clear_detaches_cancels_even_after_expiry_and_keeps_future_indexes() {
        use crate::runtime::{Authority, Plan};
        // 第 3 轮最后一张单已过期，allocate 清空挂单时仍须作废全部预约撤单。
        let mut world = crate::World::new(5);
        world.catalogue_mut().register_good(2, &[], 0).unwrap();
        world
            .configure(crate::tests::trading_definition(&world))
            .unwrap();
        let mut bank = Bank {
            allocate_mode: true,
            intervals: Some((10, 2)),
            ..Default::default()
        };
        let mut state = State::new(&world, 1, "1".into(), &bank).unwrap();
        let order = Listing {
            seller_id: 3,
            buyer_id: 0,
            good_id: 2,
            qty: 100,
            price_min: 0,
            price_max: 10,
            deleted_at: 3,
            duration: None,
        };
        state.schedule.requests.listings.at_mut(1).push(order);
        let (mut state, _) = state.advance(&bank).unwrap();
        for t in [4, 6] {
            state.schedule.requests.cancels.at_mut(t).push((3, 0));
        }
        for t in [5, 6] {
            state.schedule.requests.listings.at_mut(t).push(Listing {
                deleted_at: 9,
                ..order
            });
        }
        let (state, _) = state.advance(&bank).unwrap();
        let bytes = state.snapshot().unwrap();
        let state = State::restore(&bytes, "1", &bank).unwrap();
        assert_eq!(state.snapshot().unwrap(), bytes);
        let view = |s: &Schedule| Plan::new(s, Authority::AllocateSubjects(vec![3].into()), 3);
        let old = view(&state.schedule);
        assert_eq!(old.ticks(Queue::Cancels).unwrap(), [4, 6]);
        assert_eq!(old.ticks(Queue::GoodsOrders).unwrap(), [5, 6]);
        let original = state.schedule.clone();
        bank.clear_orders = true;
        let (state, report) = state.advance(&bank).unwrap();
        assert_eq!(report.expired, 1);
        assert!(view(&state.schedule)
            .ticks(Queue::Cancels)
            .unwrap()
            .is_empty());
        assert_eq!(old.ticks(Queue::Cancels).unwrap(), [4, 6]);
        let kept = &state.schedule.requests.listings;
        assert!(Arc::ptr_eq(
            &kept.batches,
            &original.requests.listings.batches
        ));
        assert!(Arc::ptr_eq(
            &kept.owners,
            &original.requests.listings.owners
        ));
        let mut state = State::restore(&state.snapshot().unwrap(), "1", &bank).unwrap();
        bank.clear_orders = false;
        for _ in 4..=6 {
            state = state.advance(&bank).unwrap().0;
        }
        assert_eq!(state.book.next_id(), 3);
        assert_eq!(state.macro_orders().get(1).unwrap().created_at, 5);
        assert_eq!(state.macro_orders().get(2).unwrap().created_at, 6);
    }

    #[test]
    fn checkpoint_preserves_sparse_direct_trades_and_rejects_market_sources() {
        let mut world = crate::World::new(5);
        world.catalogue_mut().register_good(2, &[], 0).unwrap();
        world
            .configure(crate::tests::trading_definition(&world))
            .unwrap();
        let bank = Bank::default();
        let state = State::new(&world, 1, "1".into(), &bank).unwrap();
        let (mut state, _) = state.advance(&bank).unwrap();
        let far = u32::MAX - 1;
        let rows = &mut state.schedule.queues_mut(far).goods;
        for price in [3, 1, 3] {
            rows.push(Proposal::direct(3, 4, 2, 1, price));
        }
        let saved = state.snapshot().unwrap();
        let mut restored = State::restore(&saved, "1", &bank).unwrap();
        assert_eq!(restored.snapshot().unwrap(), saved);
        let (q, _) = restored.schedule.take(far);
        assert!(q.goods.iter().all(|f| f.source.is_none()));
        assert_eq!(
            q.goods.iter().map(|f| f.price).collect::<Vec<_>>(),
            [3, 1, 3]
        );
        let mut archive: serde_json::Value = serde_json::from_str(&saved).unwrap();
        for field in ["ask_order", "bid_order"] {
            archive["schedule"]["queues"][far.to_string()]["goods"][0][field] = 1.into();
            assert!(State::restore(&archive.to_string(), "1", &bank).is_err());
        }
    }

    #[test]
    fn restore_after_failed_delivery_recovers_schedule_and_listing_ids() {
        let mut world = crate::World::new(5);
        world.catalogue_mut().register_good(2, &[], 0).unwrap();
        world
            .configure(crate::tests::trading_definition(&world))
            .unwrap();
        world.seed_holding(3, 2, 2).unwrap();
        world.seed_money(4, 10).unwrap();
        let bank = Bank::default();
        let mut state = State::new(&world, 1, "1".into(), &bank).unwrap();
        state
            .schedule
            .queues_mut(2)
            .goods
            .push(Proposal::direct(3, 4, 2, 1, 3));
        state.schedule.requests.listings.at_mut(2).push(Listing {
            seller_id: 3,
            buyer_id: 0,
            good_id: 2,
            qty: 1,
            price_min: 4,
            price_max: 4,
            deleted_at: 10,
            duration: None,
        });
        let (state, report) = state.advance(&bank).unwrap();
        assert_eq!(report.proposed, 0);
        assert!(state.book.open_orders().is_empty());
        let checkpoint = state.snapshot().unwrap();
        assert_eq!(
            state
                .advance(&Bank {
                    fail_delivery: true,
                    ..Default::default()
                })
                .err()
                .as_deref(),
            Some("交付失败")
        );
        let state = State::restore(&checkpoint, "1", &bank).unwrap();
        assert_eq!(state.tick(), 2);
        assert_eq!(state.hold(4, 0), 10);
        let (mut state, report) = state.advance(&bank).unwrap();
        assert_eq!(report.cleared_now, [1]);
        assert_eq!(state.book.open_orders()[0].order_id, 0);
        state.schedule.requests.cancels.at_mut(3).push((3, 0));
        let (state, report) = state.advance(&bank).unwrap();
        assert_eq!(report.proposed, 0);
        assert!(state.book.open_orders().is_empty());
        assert_eq!(state.hold(4, 0), 7);
        state.verify().unwrap();
    }

    #[test]
    fn sparse_ticks_and_fifo_survive_discarded_trial() {
        let mut schedule = Schedule::default();
        let far = u32::MAX - 1;
        for e in [5, 4] {
            schedule.queues_mut(far).layoffs.push((e, 1));
            schedule.queues_mut(far).production.push((e, 8, 2));
            schedule.requests.cancels.at_mut(far).push((e, e.into()));
        }
        let goods = Proposal::direct(3, 4, 2, 1, 9);
        let mut loan = Proposal::direct(3, 4, 0, 3, 5);
        loan.duration = Some(7);
        let queues = schedule.queues_mut(far);
        queues.goods.push(goods);
        queues.loans.push(loan);
        queues.employment.push(Proposal::direct(6, 4, 1, 1, 5));
        schedule.queues_mut(2).layoffs.push((3, 1));
        let mut trial = schedule.clone();
        assert!(trial.take(1).0.is_empty());
        assert!(Arc::ptr_eq(&schedule.queues.batches, &trial.queues.batches));
        assert_eq!(trial.take(2).0.layoffs, [(3, 1)]);
        assert!(Arc::ptr_eq(
            &schedule.queues.batches[&far],
            &trial.queues.batches[&far]
        ));
        assert_eq!(trial.queues.batches.len(), 1);
        trial.queues.at_mut(far).production.clear();
        trial.take(far);
        drop(trial);

        assert_eq!(schedule.take(2).0.layoffs, [(3, 1)]);
        let (mut q, r) = schedule.take(far);
        q.enqueue_fills([
            vec![crate::Fill {
                seller_id: 3,
                buyer_id: 4,
                good_id: 2,
                qty: 1,
                price: 9,
                duration: None,
                ask_order: 12,
                bid_order: 13,
            }],
            vec![],
            vec![],
        ]);
        assert!(q.goods[0].source.is_none());
        assert_eq!(q.goods[1].source.unwrap().ask_order, 12);
        assert_eq!(q.loans[0].duration, Some(7));
        assert_eq!(q.employment[0].seller_id, 6);
        assert_eq!(q.layoffs, [(5, 1), (4, 1)]);
        assert_eq!(q.production, [(5, 8, 2), (4, 8, 2)]);
        assert_eq!(r.cancels, [(5, 5), (4, 4)]);
        let (q, r) = schedule.take(far);
        assert!(q.is_empty() && r.cancels.is_empty());
    }

    #[test]
    fn discard_entities_keeps_unrelated_batches_shared_and_ordered() {
        let mut base = Schedule::default();
        let far = u32::MAX - 1;
        base.queues_mut(far).production.push((7, 1, 2));
        base.requests.cancels.at_mut(far).push((7, 2));
        for (seller, buyer) in [(3, 5), (4, 5), (3, 4), (5, 3)] {
            base.queues_mut(2)
                .goods
                .push(Proposal::direct(seller, buyer, 2, 1, 9));
        }
        base.queues_mut(3).layoffs.push((4, 1));
        base.requests.cancels.at_mut(3).push((4, 9));
        let mut trial = base.clone();
        trial.discard_entities(|e| e == 4);
        assert!(Arc::ptr_eq(
            &base.queues.batches[&far],
            &trial.queues.batches[&far]
        ));
        assert!(Arc::ptr_eq(
            &base.requests.cancels.batches[&far],
            &trial.requests.cancels.batches[&far]
        ));
        assert!(
            !trial.queues.batches.contains_key(&3)
                && !trial.requests.cancels.batches.contains_key(&3)
        );
        let kept: Vec<_> = trial
            .take(2)
            .0
            .goods
            .iter()
            .map(|f| (f.seller_id, f.buyer_id))
            .collect();
        assert_eq!(kept, [(3, 5), (5, 3)]);
        assert_eq!(base.take(2).0.goods.len(), 4);
    }

    #[test]
    #[ignore = "手动运行排程复制基准，计时不作门禁阈值"]
    fn benchmark_schedule() {
        let mut deep = Map::new();
        let mut shared = Timeline::default();
        for t in 1..=1024 {
            let tick = t * 1_000_000;
            let mut batch = TickQueues::default();
            batch.production = vec![(4, 8, 2); 128];
            *shared.at_mut(tick) = batch.clone();
            deep.insert(tick, batch);
        }
        for tick in [1, 1_000_000] {
            let start = Instant::now();
            for _ in 0..100 {
                let mut trial = black_box(&deep).clone();
                black_box(trial.remove(&tick));
                black_box(trial);
            }
            let elapsed = start.elapsed();
            let start = Instant::now();
            for _ in 0..100 {
                let mut trial = black_box(&shared).clone();
                black_box(trial.take(tick));
                black_box(trial);
            }
            println!("tick={tick} deep={elapsed:?} shared={:?}", start.elapsed());
        }
    }
}
