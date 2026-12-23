/// 清算表：`tick -> 该 tick 到期的成交单批次`（design 2.3）。
///
/// 索引键就是成交单的 `deleted_at`，没有别的规则。结算 tick 恰为本 tick 的单
/// 自然落在 `清算[成交 tick]`，由紧随其后的清算本次结掉。
#[derive(Clone, Debug, Default, serde::Serialize, serde::Deserialize)]
pub struct ClearingTable {
    /// (到期 tick, order_id)，按 (tick, order_id) 升序，同一 tick 内 id 升序。
    entries: Vec<(u32, u64)>,
}

impl ClearingTable {
    pub fn new() -> Self {
        ClearingTable {
            entries: Vec::new(),
        }
    }

    /// 塞一条。
    pub fn insert(&mut self, due_tick: u32, order_id: u64) {
        let pos = self
            .entries
            .binary_search_by(|&(t, id)| (t, id).cmp(&(due_tick, order_id)))
            .unwrap_or_else(|e| e);
        self.entries.insert(pos, (due_tick, order_id));
    }

    /// 取某 tick 整批到期单（order_id 升序）。**不移除**；结算成功后再 `remove`。
    pub fn due_at(&self, tick: u32) -> Vec<u64> {
        self.entries
            .iter()
            .filter(|&&(t, _)| t == tick)
            .map(|&(_, id)| id)
            .collect()
    }

    /// 从表里移除一条（结算完 / 撤单）。
    pub fn remove(&mut self, due_tick: u32, order_id: u64) -> bool {
        match self
            .entries
            .binary_search_by(|&(t, id)| (t, id).cmp(&(due_tick, order_id)))
        {
            Ok(p) => {
                self.entries.remove(p);
                true
            }
            Err(_) => false,
        }
    }

    pub fn len(&self) -> usize {
        self.entries.len()
    }

    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }

    /// 全部条目（存档 / 调试用）。
    pub fn entries(&self) -> &[(u32, u64)] {
        &self.entries
    }
}
