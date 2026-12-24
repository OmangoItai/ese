//! 按绝对执行轮次稀疏存储。轮初副本共享索引，写入时只复制索引和受影响的队列。
use super::{Declarations, Map, TickQueues};
use crate::Listing;
use std::sync::Arc;
pub(crate) mod plan;

#[derive(Clone, Default)]
pub(super) struct Requests {
    pub(super) listings: Vec<Listing>,
    pub(super) cancels: Vec<(u32, u64)>,
}

#[derive(Clone, Default)]
struct Timeline<T>(Arc<Map<u32, Arc<T>>>);

impl<T: Clone + Default> Timeline<T> {
    fn at_mut(&mut self, tick: u32) -> &mut T {
        Arc::make_mut(Arc::make_mut(&mut self.0).entry(tick).or_default())
    }

    fn take(&mut self, tick: u32) -> T {
        if !self.0.contains_key(&tick) {
            return T::default();
        }
        let batch = Arc::make_mut(&mut self.0).remove(&tick).unwrap();
        Arc::unwrap_or_clone(batch)
    }
}

#[derive(Clone, Default)]
pub(super) struct Schedule {
    queues: Timeline<TickQueues>,
    requests: Timeline<Requests>,
}

impl Schedule {
    pub(super) fn queues_mut(&mut self, tick: u32) -> &mut TickQueues {
        self.queues.at_mut(tick)
    }

    pub(super) fn append(&mut self, tick: u32, entity: u32, ds: Declarations) {
        if ds.layoffs != 0 || !ds.production.is_empty() {
            let queues = self.queues_mut(tick);
            if ds.layoffs != 0 {
                queues.layoffs.push((entity, ds.layoffs));
            }
            queues
                .production
                .extend(ds.production.into_iter().map(|(r, n)| (entity, r, n)));
        }
        if !ds.listings.is_empty() || !ds.cancels.is_empty() {
            let requests = self.requests.at_mut(tick);
            requests.listings.extend(ds.listings);
            requests
                .cancels
                .extend(ds.cancels.into_iter().map(|id| (entity, id)));
        }
    }

    pub(super) fn take(&mut self, tick: u32) -> (TickQueues, Requests) {
        (self.queues.take(tick), self.requests.take(tick))
    }

    pub(super) fn discard_requests(&mut self) {
        self.requests = Timeline::default();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::{policy::SourceOrders, Proposal};
    use crate::runtime::{Decision, DecisionScope, EnterpriseView, Policy, State};
    use std::{hint::black_box, time::Instant};

    struct Bank {
        fail_delivery: bool,
    }

    impl Policy for Bank {
        type Error = String;
        fn custom(&self) -> Result<bool, String> {
            Ok(false)
        }
        fn decision_scopes(
            &self,
            _: u32,
            _: &Map<u32, Vec<u32>>,
        ) -> Result<Vec<DecisionScope>, String> {
            Ok(vec![])
        }
        fn decide(
            &self,
            _: usize,
            _: Vec<Decision<'_>>,
            _: plan::Plan,
        ) -> Result<crate::runtime::DecisionResult, String> {
            unreachable!()
        }
        fn regulate(&self, _: u32, _: u32, _: u32) -> Result<Declarations, String> {
            Ok(Declarations {
                tax_ratio: (0, 1),
                ..Default::default()
            })
        }
        fn order_due(&self, ids: &[u64]) -> Result<Vec<u64>, String> {
            if self.fail_delivery && !ids.is_empty() {
                return Err("交付失败".into());
            }
            Ok(ids.to_vec())
        }
        fn order_debts(&self, _: Map<u64, (i64, i64)>) -> Result<Option<Vec<(u64, i64)>>, String> {
            Ok(None)
        }
        fn declare_bankruptcy(&self, _: Map<u32, EnterpriseView<'_>>) -> Result<Vec<u32>, String> {
            Ok(vec![])
        }
        fn rank_orders(&self, _: Map<u64, u32>) -> Result<Option<[Vec<u64>; 3]>, String> {
            Ok(None)
        }
        fn lending(&self, _: &crate::Order, _: &crate::Order) -> Result<(i64, i64), String> {
            unreachable!()
        }
        fn pricing(&self, _: Decision<'_>, _: Decision<'_>) -> Result<(i64, i64), String> {
            unreachable!()
        }
        fn allocate(&self, _: plan::Plan) -> Result<crate::runtime::Submission, String> {
            unreachable!()
        }
        fn admit(&self, _: &Proposal) -> Result<bool, String> {
            Ok(true)
        }
    }

    #[test]
    fn failed_delivery_rolls_back_consumption_and_listing_ids() {
        let mut world = crate::World::new(5);
        world.catalogue_mut().register_good(2, &[], 0).unwrap();
        world.configure(crate::tests::definition()).unwrap();
        world.seed_holding(3, 2, 2).unwrap();
        world.seed_money(4, 10).unwrap();
        let bank = Bank {
            fail_delivery: false,
        };
        let mut state = State::new(&world, 1, "1".into(), &bank).unwrap();
        state
            .schedule
            .queues_mut(2)
            .enqueue_fills([Proposal::custom(3, 4, 2, 1, 3)]);
        state.schedule.append(
            2,
            3,
            Declarations {
                listings: vec![Listing {
                    seller_id: 3,
                    buyer_id: 0,
                    good_id: 2,
                    qty: 1,
                    price_min: 4,
                    price_max: 4,
                    deleted_at: 10,
                    duration: None,
                }],
                ..Default::default()
            },
        );
        state.schedule.append(
            3,
            3,
            Declarations {
                cancels: vec![0],
                ..Default::default()
            },
        );
        assert_eq!(state.advance(&bank).unwrap().proposed, 0);
        assert!(state.book.open_orders().is_empty());
        let mut trial = state.clone();
        assert_eq!(
            trial
                .advance(&Bank {
                    fail_delivery: true
                })
                .err()
                .as_deref(),
            Some("交付失败")
        );
        assert_eq!(state.tick(), 2);
        assert_eq!(state.hold(4, 0), 10);
        assert_eq!(state.advance(&bank).unwrap().cleared_now, [1]);
        assert_eq!(state.book.open_orders()[0].order_id, 0);
        assert_eq!(state.advance(&bank).unwrap().proposed, 0);
        assert!(state.book.open_orders().is_empty());
        assert_eq!(state.hold(4, 0), 7);
        state.verify().unwrap();
    }

    #[test]
    fn sparse_ticks_and_fifo_survive_discarded_trial() {
        let mut schedule = Schedule::default();
        let far = u32::MAX - 1;
        for e in [5, 4] {
            schedule.append(
                far,
                e,
                Declarations {
                    layoffs: 1,
                    production: vec![(8, 2)],
                    cancels: vec![e.into()],
                    ..Default::default()
                },
            );
        }
        let goods = Proposal::custom(3, 4, 2, 1, 9);
        let mut loan = Proposal::custom(3, 4, 0, 3, 5);
        loan.duration = Some(7);
        schedule
            .queues
            .at_mut(far)
            .enqueue_fills([goods, loan, Proposal::custom(6, 4, 1, 1, 5)]);
        schedule.append(
            2,
            3,
            Declarations {
                layoffs: 1,
                ..Default::default()
            },
        );
        let mut trial = schedule.clone();
        assert!(trial.take(1).0.is_empty());
        assert!(Arc::ptr_eq(&schedule.queues.0, &trial.queues.0));
        assert_eq!(trial.take(2).0.layoffs, [(3, 1)]);
        assert!(Arc::ptr_eq(&schedule.queues.0[&far], &trial.queues.0[&far]));
        assert_eq!(trial.queues.0.len(), 1);
        trial.queues.at_mut(far).production.clear();
        trial.take(far);
        drop(trial);

        assert_eq!(schedule.take(2).0.layoffs, [(3, 1)]);
        let (mut q, r) = schedule.take(far);
        let mut market = goods;
        market.source = Some(SourceOrders {
            ask_order: 12,
            bid_order: 13,
        });
        q.enqueue_fills([market]);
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
