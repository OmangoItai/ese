use super::{invalid, Policy, State, TickQueues, TickReport};

impl State {
    /// 在本轮副本上依次执行，返回前不发布到调用方的状态。
    pub(crate) fn advance<P: Policy>(&mut self, policy: &P) -> Result<TickReport, P::Error> {
        let tick = self.tick;
        let mut queues = TickQueues::default();
        // P1 先交付旧单，再偿债和裁决破产。
        let expired = if self.custom {
            0
        } else {
            self.book.take_expired(tick).len()
        };
        self.complete()?;
        let cleared_past = self.clear(policy)?;
        self.service(policy)?;

        // P2 汇齐决策后再执行生产，本轮政策留到交付完成后生效。
        let d = self.decide(policy, &mut queues)?;
        self.execute_layoffs(&mut queues)?;
        self.produce(&mut queues)?;
        let next = policy.regulate(
            tick,
            &self.mi,
            &self.gov,
            self.tax,
            self.business.definition.bank_id,
            self.business.definition.government_id,
        )?;
        if next.tax_ratio.1 <= 0 || next.tax_ratio.0 < 0 || next.tax_ratio.0 > next.tax_ratio.1 {
            return Err(invalid("税率超出范围").into());
        }

        // P3 两种分配路径共用逐笔执行与当轮交付。
        let (skipped, fills) = if !self.custom {
            (self.list(d)?, self.allocate(policy)?)
        } else {
            (0, self.custom_fills(policy)?)
        };
        queues.enqueue_fills(fills);
        let proposed = queues.proposed_len();
        let (stats, accepted) = self.commit(policy, &mut queues)?;
        let cleared_now = self.clear(policy)?;
        self.tax = next.tax_ratio;
        self.gov = next.gov_next.into_iter().collect();
        self.check_tick()?;
        self.publish_market(stats)?;
        let moves = std::mem::take(&mut self.moves);
        debug_assert!(queues.is_empty());
        queues.clear();
        self.tick = tick.checked_add(1).ok_or_else(|| invalid("tick 溢出"))?;
        Ok(TickReport {
            tick,
            expired,
            cleared_past,
            skipped,
            proposed,
            accepted,
            cleared_now,
            moves,
        })
    }
}
