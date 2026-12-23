use super::{invalid, KernelResult, Map, Proposal, State};
use crate::{Cell, Move};

// 生产的投入或产出只有一端是账格，另一端在 JSONL 中记 null。
#[derive(Clone)]
pub(crate) struct LogMove {
    pub(crate) template: &'static str,
    pub(crate) good_id: u32,
    pub(crate) from: Option<Cell>,
    pub(crate) to: Option<Cell>,
    pub(crate) qty: i64,
}

pub(super) type MarketStats = Map<u32, (i128, i128)>;

pub(crate) struct Receipt {
    pub order_id: u64,
    pub due_at: u32,
    pub tax: i64,
    pub price: i64,
    pub qty: i64,
}
pub(crate) enum Accepted {
    Special(Proposal),
    Goods(Receipt),
}

pub(crate) struct TickReport {
    pub tick: u32,
    pub expired: usize,
    pub cleared_past: Vec<u64>,
    pub skipped: usize,
    pub proposed: usize,
    pub accepted: Vec<Accepted>,
    pub cleared_now: Vec<u64>,
    pub(crate) moves: Vec<LogMove>,
}

impl State {
    pub(super) fn transfer(&mut self, m: Move) -> KernelResult<()> {
        self.ledger.apply(m).map_err(invalid)?;
        if m.qty > 0 {
            self.moves.push(LogMove {
                template: m.kind,
                good_id: m.good_id,
                from: Some(m.from),
                to: Some(m.to),
                qty: m.qty,
            });
        }
        Ok(())
    }
    pub(super) fn publish_market(&mut self, stats: MarketStats) -> KernelResult<()> {
        self.mi.clear();
        for (g, (sum, n)) in stats {
            let noise = self.draw()?;
            let mean = (sum / n) as i64;
            self.mi
                .insert(g, mean.saturating_add((noise % 3) as i64 - 1).max(0));
        }
        Ok(())
    }
}
