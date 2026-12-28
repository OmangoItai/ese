use super::{BusinessView, Map, Pending};
use crate::{Fill, Order};
use serde::{Deserialize, Serialize};
#[derive(Clone, Debug, Default)]
pub struct Declarations {
    /// 政府当前生效的税率（num, den）。
    pub tax_ratio: (i64, i64),
    /// 政府实体 id：**全系统唯一的一个政府**（design 3.1）。由建世界时登记后填进来，
    /// 不是 A 段能给的东西——声明里写这个键会被当成未知键拒掉。
    pub government_id: u32,

    pub bank_id: u32,
    /// 政府策略要写的 t+1 生效参数（命名与取值由政府策略决定，内核不预设）。
    pub gov_next: Vec<(String, i64)>,
}

/// design §2.5 同一执行轮次的五个 FIFO 队列。
#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct TickQueues {
    pub(crate) loans: Vec<Proposal>,
    pub(crate) layoffs: Vec<(u32, i64)>,
    pub(crate) goods: Vec<Proposal>,
    pub(crate) employment: Vec<Proposal>,
    pub(crate) production: Vec<(u32, u32, i64)>,
}

impl TickQueues {
    pub(crate) fn enqueue_fills(&mut self, fills: impl IntoIterator<Item = Proposal>) {
        for fill in fills {
            match fill.good_id {
                0 => self.loans.push(fill),
                1 => self.employment.push(fill),
                _ => self.goods.push(fill),
            }
        }
    }

    pub(crate) fn proposed_len(&self) -> usize {
        self.loans.len() + self.goods.len() + self.employment.len()
    }

    pub(crate) fn clear(&mut self) {
        self.loans.clear();
        self.layoffs.clear();
        self.goods.clear();
        self.employment.clear();
        self.production.clear();
    }

    pub(crate) fn is_empty(&self) -> bool {
        self.proposed_len() == 0 && self.layoffs.is_empty() && self.production.is_empty()
    }
}

// 市场撮合附带两张挂单；用户直接分配的记录没有挂单来源。
#[derive(Serialize, Clone, Copy)]
#[cfg_attr(test, derive(Debug, PartialEq))]
pub(crate) struct SourceOrders {
    pub(crate) ask_order: u64,
    pub(crate) bid_order: u64,
}

#[derive(Serialize, Deserialize, Clone, Copy)]
#[cfg_attr(test, derive(Debug, PartialEq))]
#[serde(deny_unknown_fields)]
pub(crate) struct Proposal {
    pub(crate) seller_id: u32,
    pub(crate) buyer_id: u32,
    // 只有直接安排能跨轮。市场来源仅在当轮对外输出，存档不得带挂单 ID。
    #[serde(flatten, skip_deserializing)]
    pub(crate) source: Option<SourceOrders>,
    // 仅 P1.2 经清算校验后设置，用户指令和跨轮排程均不能携带。
    #[serde(skip)]
    pub(super) liquidation: bool,
    pub(crate) good_id: u32,
    pub(crate) qty: i64,
    pub(crate) price: i64,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) duration: Option<u32>,
}

impl From<Fill> for Proposal {
    fn from(f: Fill) -> Self {
        Self {
            seller_id: f.seller_id,
            buyer_id: f.buyer_id,
            source: Some(SourceOrders {
                ask_order: f.ask_order,
                bid_order: f.bid_order,
            }),
            liquidation: false,
            good_id: f.good_id,
            qty: f.qty,
            price: f.price,
            duration: f.duration,
        }
    }
}

impl Proposal {
    pub(crate) fn custom(
        seller_id: u32,
        buyer_id: u32,
        good_id: u32,
        qty: i64,
        price: i64,
    ) -> Self {
        Self {
            seller_id,
            buyer_id,
            good_id,
            qty,
            price,
            source: None,
            liquidation: false,
            duration: None,
        }
    }
}

#[derive(Clone, Copy)]
pub(crate) struct OrderView<'a> {
    pub order: &'a Order,
    pub pending: Option<&'a Pending>,
}

#[derive(Serialize, Deserialize)]
#[serde(transparent)]
pub(crate) struct DecisionScope {
    /// 挂载项在当前策略配置中的位置，不参与调度排序。
    #[serde(skip)]
    pub slot: usize,
    pub members: Vec<u32>,
}

pub(crate) struct Submission {
    pub edits: Vec<super::Edit>,
    pub interval: u32,
}

pub(crate) struct Decision<'a> {
    pub entity: u32,
    pub labels: &'a [u32],
    pub rows: Map<u32, [i64; 3]>,
    pub orders: Vec<OrderView<'a>>,
    pub business: BusinessView<'a>,
}

#[derive(Serialize, Clone, Copy)]
pub(crate) struct CaseDebt {
    pub creditor_id: u32,
    pub debtor_id: u32,
    pub outstanding: i64,
    pub due_tick: u32,
    pub wage: bool,
}

#[derive(Serialize, Clone, Copy)]
pub(crate) struct CaseOrder {
    pub seller_id: u32,
    pub buyer_id: u32,
    pub good_id: u32,
    pub qty: i64,
    pub due_tick: u32,
    pub net: i64,
}

#[derive(Default, Serialize)]
pub(crate) struct EnterpriseView<'a> {
    pub bankrupt: bool,
    pub cash: i64,
    pub inventory: Map<u32, i64>,
    pub debts: Map<u64, CaseDebt>,
    pub claims: Map<u64, CaseDebt>,
    pub pending_orders: Map<u64, CaseOrder>,
    pub production: Vec<&'a super::business::Task>,
    pub employed: i64,
    pub accrued_wages: i64,
}

#[derive(Serialize, Deserialize, Clone, Copy)]
#[serde(tag = "kind", deny_unknown_fields)]
pub(crate) enum Liquidation {
    SettleInKind {
        e: u32,
        debt_id: u64,
        good_id: u32,
        qty: i64,
        amount: i64,
    },
    Auction {
        e: u32,
        buyer_id: u32,
        good_id: u32,
        qty: i64,
        price: i64,
    },
    WriteOff {
        e: u32,
        debt_id: u64,
        amount: i64,
    },
    TransferAsset {
        e: u32,
        recipient_id: u32,
        good_id: u32,
        qty: i64,
    },
    AssignClaim {
        e: u32,
        recipient_id: u32,
        debt_id: u64,
    },
}

// 策略异常由适配器保留。
pub(crate) trait Policy: Sync {
    type Error: From<String> + Send;
    /// 仅在阶段边界发布，阶段内的所有宏观调用共用这一版只读视图。
    fn observe(&self, _state: &super::State) -> Result<(), Self::Error> {
        Ok(())
    }
    /// 本轮宏观入口共同提交的下一轮切换请求。发生冲突时整轮不得发布。
    fn pending_switch(&self) -> Result<Option<(bool, bool)>, Self::Error> {
        Ok(None)
    }
    #[cfg(test)]
    fn checkpoint(&self, _name: &'static str, _start: bool) {}
    #[cfg(test)]
    fn serial_execution(&self) -> bool {
        false
    }
    fn custom(&self) -> Result<bool, Self::Error>;
    fn same_decision(
        &self,
        previous: &Self,
        slot: Option<usize>,
        previous_slot: Option<usize>,
    ) -> Result<bool, Self::Error>;
    fn decision_scopes(
        &self,
        count: u32,
        labels: &Map<u32, Vec<u32>>,
    ) -> Result<Vec<DecisionScope>, Self::Error>;
    fn decide(
        &self,
        slot: usize,
        subjects: Vec<Decision<'_>>,
        plan: super::Plan,
    ) -> Result<Submission, Self::Error>;
    fn regulate(&self, tick: u32, bank: u32, government: u32) -> Result<Declarations, Self::Error>;
    fn phase(&self, _name: &'static str) {}
    fn has_order_due(&self) -> bool {
        true
    }
    fn has_order_debts(&self) -> bool {
        true
    }
    fn has_declare_bankruptcy(&self) -> bool {
        true
    }
    fn order_due(&self, ids: &[u64]) -> Result<Vec<u64>, Self::Error>;
    // 债务 ID -> (未偿余额, 债务人可用现金)。None 表示未挂载策略。
    fn order_debts(
        &self,
        debts: Map<u64, (i64, i64)>,
    ) -> Result<Option<Vec<(u64, i64)>>, Self::Error>;
    fn declare_bankruptcy(
        &self,
        states: Map<u32, EnterpriseView<'_>>,
    ) -> Result<(Vec<u32>, Vec<Liquidation>), Self::Error>;
    fn market(
        &self,
        state: &std::sync::Arc<super::State>,
    ) -> Result<crate::market::Groups<Fill>, Self::Error>;
    fn allocate(&self, plan: super::Plan) -> Result<Submission, Self::Error>;
    fn admit(&self, proposal: &Proposal) -> Result<bool, Self::Error>;
}

#[cfg(test)]
mod tests {
    use super::*;

    fn proposal(good_id: u32, price: i64) -> Proposal {
        Proposal::custom(3, 4, good_id, 1, price)
    }

    #[test]
    fn five_queues_classify_and_preserve_declaration_order() {
        let mut queues = TickQueues::default();
        assert!(queues.is_empty());
        queues.layoffs.extend([(4, 1), (5, 2)]);
        queues.production.extend([(4, 8, 2), (4, 9, 1)]);
        queues.enqueue_fills([
            proposal(2, 20),
            proposal(0, 10),
            proposal(1, 30),
            proposal(0, 11),
            proposal(3, 21),
            proposal(1, 31),
        ]);

        let prices = |fills: &[Proposal]| fills.iter().map(|f| f.price).collect::<Vec<_>>();
        assert_eq!(prices(&queues.loans), [10, 11]);
        assert_eq!(prices(&queues.goods), [20, 21]);
        assert_eq!(prices(&queues.employment), [30, 31]);
        assert_eq!(queues.layoffs, [(4, 1), (5, 2)]);
        assert_eq!(queues.production, [(4, 8, 2), (4, 9, 1)]);
        assert_eq!(queues.proposed_len(), 6);

        queues.clear();
        assert!(queues.is_empty());
        assert_eq!(queues.proposed_len(), 0);
    }
}
