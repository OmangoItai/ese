use super::{invalid, Policy, State, TickReport};

impl State {
    /// 在本轮副本上依次执行，返回前不发布到调用方的状态。
    pub(crate) fn advance<P: Policy>(&mut self, policy: &P) -> Result<TickReport, P::Error> {
        let tick = self.tick;
        // P1 先交付旧单，再偿债和裁决破产。
        let expired = if self.custom {
            0
        } else {
            self.book.take_expired(tick).len()
        };
        self.complete()?;
        let cleared_past = self.clear(policy)?;
        self.service(policy)?;

        // P2 只收集决策，政府和各主体均读取清算后的状态。
        if !self.custom {
            self.decide(policy)?;
        }
        let next = policy.regulate(
            tick,
            self.business.definition.bank_id,
            self.business.definition.government_id,
        )?;
        if next.tax_ratio.1 <= 0 || next.tax_ratio.0 < 0 || next.tax_ratio.0 > next.tax_ratio.1 {
            return Err(invalid("税率超出范围").into());
        }

        // P3 两种分配路径共用逐笔执行与当轮交付。
        // 中央计划到期时先查改含当轮在内的排程，再统一取出，避免当轮指令丢失。
        if self.custom {
            self.central_plan(policy)?;
        }
        let (mut queues, requests) = self.schedule.take(tick);
        let skipped = if self.custom {
            0
        } else {
            let skipped = self.list(requests)?;
            queues.enqueue_fills(self.allocate(policy)?);
            skipped
        };
        let proposed = queues.proposed_len();
        let (stats, accepted) = self.commit(policy, &mut queues)?;
        let cleared_now = self.clear(policy)?;
        // P3.5 可用当轮雇员与已交付原料，产出不再参与本轮交易。
        self.produce(&mut queues)?;
        // P3.6 下一轮才按新政策交易。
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
