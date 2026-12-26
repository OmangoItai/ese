use super::{execution::Execution, invalid, stage, KernelResult, Policy, State, TickReport};
use std::{mem, thread};

impl State {
    fn prepare(&mut self, policy: &impl Policy) -> KernelResult<usize> {
        let tick = self.tick;
        if self.custom || !self.book.expiry_due(tick) {
            self.complete()?;
            return Ok(0);
        }
        // 只转移订单簿，完工分支独占在制、库存、人员和流水。
        let mut book = mem::take(&mut self.book);
        let (expired, completed) = thread::scope(|s| {
            let expired = s.spawn(|| stage(policy, "expiry", || book.take_expired(tick).len()));
            let completed = stage(policy, "completion", || self.complete());
            (expired.join().unwrap(), completed)
        });
        self.book = book;
        completed?;
        Ok(expired)
    }

    /// 各分支只写本轮副本，成功后由调用方一次发布。
    pub(crate) fn advance<P: Policy>(mut self, policy: &P) -> Result<(Self, TickReport), P::Error> {
        let tick = self.tick;
        // P1 先交付旧单，再偿债和裁决破产。
        let expired = self.prepare(policy)?;
        policy.observe(&self)?;
        let cleared_past = stage(policy, "clearing", || self.clear(policy))?;
        let defaults = self.service(policy)?;

        // P2 汇齐本轮到期的作用域和政府决策后，才能登记挂单。
        policy.observe(&self)?;
        let next = self.decisions(policy)?;
        if next.tax_ratio.1 <= 0 || next.tax_ratio.0 < 0 || next.tax_ratio.0 > next.tax_ratio.1 {
            return Err(invalid("税率超出范围").into());
        }

        // P3 两种分配路径共用逐笔执行与当轮交付。
        // P3.2 仍能看到当轮排程。P3.1 只消费挂撤请求。
        let skipped = if self.custom {
            policy.observe(&self)?;
            self.central_plan(policy)?;
            0
        } else {
            let requests = self.schedule.take_requests(tick);
            let skipped = self.list(requests)?;
            self.sample_book(false)?;
            policy.observe(&self)?;
            // 仅在 market 期间共享当前状态，试算按需读取双方，不复制世界。
            let state = std::sync::Arc::new(self);
            let fills = state.allocate(policy)?;
            self = std::sync::Arc::unwrap_or_clone(state);
            if !fills.is_empty() {
                self.schedule.queues_mut(tick).enqueue_fills(fills);
            }
            skipped
        };
        // 通过整份校验的市场拟成交此时已追加。P3.3 和 P3.4 共用执行前快照。
        policy.observe(&self)?;
        let (mut queues, _) = self.schedule.take(tick);
        let proposed = queues.proposed_len();
        let Execution {
            accepted,
            layoffs,
            cleared_now,
        } = self.execute(policy, &mut queues)?;
        // P3.6 下一轮才按新政策交易。
        self.tax = next.tax_ratio;
        self.gov = next.gov_next.into_iter().collect();
        self.set_pending_switch(policy.pending_switch()?);
        self.close_liquidations()?;
        self.check_tick()?;
        self.publish_market()?;
        self.publish_global()?;
        let moves = std::mem::take(&mut self.moves);
        debug_assert!(queues.is_empty());
        queues.clear();
        self.tick = tick.checked_add(1).ok_or_else(|| invalid("tick 溢出"))?;
        let report = TickReport {
            tick,
            defaults,
            expired,
            cleared_past,
            skipped,
            proposed,
            accepted,
            layoffs,
            cleared_now,
            moves,
        };
        Ok((self, report))
    }
}
