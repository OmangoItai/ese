use super::summary::{Accepted, Layoff};
use super::{random, stage, Business, Map, Policy, Proposal, State, TickQueues};
use std::{mem, sync::mpsc, thread};

pub(super) struct Execution {
    pub(super) accepted: Vec<Accepted>,
    pub(super) layoffs: Vec<Layoff>,
    pub(super) cleared_now: Vec<u64>,
}

impl Proposal {
    fn listings(&self) -> impl Iterator<Item = u64> + '_ {
        self.source.iter().flat_map(|s| [s.ask_order, s.bid_order])
    }

    fn eligible(&self, business: &Business) -> bool {
        (self.liquidation || !business.bankrupt.contains(&self.seller_id))
            && !business.bankrupt.contains(&self.buyer_id)
    }

    fn approved<P: Policy>(
        &self,
        policy: &P,
        available: impl Fn(u64) -> Option<i64>,
    ) -> Result<bool, P::Error> {
        // §4.2 只有直接安排的借贷与雇佣免审，仍须核对资源。
        if (self.source.is_some() || self.good_id >= 2) && !policy.admit(self)? {
            return Ok(false);
        }
        Ok(self
            .listings()
            .all(|id| available(id).is_some_and(|qty| qty >= self.qty)))
    }
}

impl Business {
    fn employ<P: Policy>(
        &mut self,
        policy: &P,
        tick: u32,
        employment: Vec<Proposal>,
        remaining: &mut Map<u64, i64>,
    ) -> Result<Vec<Accepted>, P::Error> {
        let mut hires = Vec::new();
        for f in employment {
            if !f.approved(policy, |id| remaining.get(&id).copied())?
                || !self.hire(tick, f.seller_id, f.buyer_id, f.qty)?
            {
                continue;
            }
            for id in f.listings() {
                *remaining.get_mut(&id).unwrap() -= f.qty;
            }
            hires.push(Accepted::Special(f));
        }
        Ok(hires)
    }
}

impl State {
    // 借贷和商品共用现金账本。只有商品开票并进入交付。
    fn transactions<P: Policy>(
        &mut self,
        policy: &P,
        fills: Vec<Proposal>,
    ) -> Result<Vec<Accepted>, P::Error> {
        let mut accepted = Vec::new();
        for f in fills {
            if !f.eligible(&self.business)
                || !f.approved(policy, |id| self.book.get(id).map(|o| o.qty))?
            {
                continue;
            }
            if f.good_id == 0 {
                if !self.lend(&f)? {
                    continue;
                }
                self.record_fill(&f, 0)?;
                if self.detailed() {
                    accepted.push(Accepted::Special(f));
                }
            } else {
                let gross = self.gross(f.qty, f.price)?;
                if self.hold(f.seller_id, f.good_id) < f.qty || self.hold(f.buyer_id, 0) < gross {
                    continue;
                }
                let receipt = self.trade(&f, gross)?;
                if self.detailed() {
                    accepted.push(Accepted::Goods(receipt));
                }
                self.record_fill(&f, gross)?;
            }
            for id in f.listings() {
                let left = self.book.get(id).unwrap().qty - f.qty;
                self.book.commit_reserve(id, left);
            }
        }
        Ok(accepted)
    }

    pub(super) fn execute<P: Policy>(
        &mut self,
        policy: &P,
        queues: &mut TickQueues,
    ) -> Result<Execution, P::Error> {
        let tick = self.tick;
        let seed = self.seed;
        let mut seq = self.seq;
        let layoffs = mem::take(&mut queues.layoffs);
        let mut employment = mem::take(&mut queues.employment);
        employment.retain(|f| f.eligible(&self.business));
        let mut labor =
            (!layoffs.is_empty() || !employment.is_empty()).then(|| self.business.split_labor());
        // 市场已校验来源类别，雇佣只会扣劳动力挂单。按单号隔离本队涉及的订单剩余量。
        let mut remaining: Map<_, _> = employment
            .iter()
            .flat_map(Proposal::listings)
            .filter_map(|id| self.book.get(id).map(|o| (id, o.qty)))
            .collect();

        let (mut accepted, goods, cleared_now, (layoffs, hires)) = thread::scope(|s| {
            let (loans_done, ready) = mpsc::channel();
            let labor_task = labor.as_mut().map(|labor| {
                let (remaining, seq) = (&mut remaining, &mut seq);
                move || -> Result<_, P::Error> {
                    let results = stage(policy, "layoffs", || {
                        labor.execute_layoffs(layoffs, tick, || random::draw(seed, tick, seq))
                    })?;
                    // 借贷失败会关闭发送端，不能把等待留到作用域退出。
                    if ready.recv().is_err() {
                        return Ok((results, Vec::new()));
                    }
                    let hires = stage(policy, "employment", || {
                        labor.employ(policy, tick, employment, remaining)
                    })?;
                    Ok((results, hires))
                }
            });
            // §7.2 单执行单元对照组在交付后就地运行同一任务，避免阻塞借贷。
            #[cfg(test)]
            let (labor_task, local) = if policy.serial_execution() {
                (None, labor_task)
            } else {
                (labor_task, None)
            };
            let worker = labor_task.map(|task| s.spawn(task));

            let loans = stage(policy, "loans", || {
                self.transactions(policy, mem::take(&mut queues.loans))
            })?;
            // 无界通道只发一次。裁员未结束也立即执行商品和零时长交付。
            let _ = loans_done.send(());
            let goods = stage(policy, "goods", || {
                self.transactions(policy, mem::take(&mut queues.goods))
            })?;
            policy.phase("P3.4");
            let cleared = stage(policy, "delivery", || self.clear(policy))?;
            let result = worker.map(|worker| worker.join().unwrap());
            #[cfg(test)]
            let result = result.or_else(|| local.map(|task| task()));
            policy.phase("P3.3");
            let labor_result = result.transpose()?.unwrap_or_default();
            Ok::<_, P::Error>((loans, goods, cleared, labor_result))
        })?;

        if let Some(mut labor) = labor {
            self.business.swap_labor(&mut labor);
            self.seq = seq;
            for (id, qty) in remaining {
                self.book.commit_reserve(id, qty);
            }
        }
        // 报告沿用固定的借贷、雇佣、商品顺序，与两个分支完成的先后无关。
        for result in &layoffs {
            self.record_release(result.actual)?;
        }
        for hire in &hires {
            if let Accepted::Special(fill) = hire {
                self.record_fill(fill, 0)?;
            }
        }
        if !self.is_allocate() {
            self.sample_book(true)?;
        }
        if self.detailed() {
            accepted.extend(hires);
            accepted.extend(goods);
        }
        policy.phase("P3.5");
        stage(policy, "production", || self.produce(queues))?;
        Ok(Execution {
            accepted,
            layoffs,
            cleared_now,
        })
    }
}
