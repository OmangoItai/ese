use super::{BusinessView, Map, Pending};
use crate::{Fill, Listing, Order};
use serde::Serialize;
#[derive(Clone, Debug, Default)]
pub struct Declarations {
    pub(crate) layoffs: Vec<(u32, i64)>,
    pub(crate) production: Vec<(u32, i64, i64)>,
    pub(crate) fires: Vec<(u32, u32, i64)>,
    pub(crate) starts: Vec<(u32, u32, i64, i64)>,
    /// 主体要挂的单（还没进订单表）。
    pub listings: Vec<Listing>,
    /// 主体要撤的挂出单。
    pub cancels: Vec<u64>,
    /// 政府当前生效的税率（num, den）。
    pub tax_ratio: (i64, i64),
    /// 政府实体 id：**全系统唯一的一个政府**（design 3.1）。由建世界时登记后填进来，
    /// 不是 A 段能给的东西——声明里写这个键会被当成未知键拒掉。
    pub government_id: u32,

    pub bank_id: u32,
    /// 政府策略要写的 t+1 生效参数（命名与取值由政府策略决定，内核不预设）。
    pub gov_next: Vec<(String, i64)>,
}

// 市场撮合附带两张挂单；用户直接分配的记录没有挂单来源。
#[derive(Serialize, Clone, Copy)]
pub(super) struct SourceOrders {
    pub(super) ask_order: u64,
    pub(super) bid_order: u64,
}

#[derive(Serialize, Clone, Copy)]
pub(crate) struct Proposal {
    pub(crate) seller_id: u32,
    pub(crate) buyer_id: u32,
    #[serde(flatten)]
    pub(super) source: Option<SourceOrders>,
    pub(crate) good_id: u32,
    pub(crate) qty: i64,
    pub(crate) price: i64,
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
            good_id: f.good_id,
            qty: f.qty,
            price: f.price,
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
        }
    }
}

pub(crate) struct OrderView<'a> {
    pub order: &'a Order,
    pub pending: Option<&'a Pending>,
}

pub(crate) struct Decision<'a> {
    pub entity: u32,
    pub tick: u32,
    pub rows: Map<u32, [i64; 3]>,
    pub orders: Vec<OrderView<'a>>,
    pub mi: &'a Map<u32, i64>,
    pub gov: &'a Map<String, i64>,
    pub tax: (i64, i64),
    pub draw: Option<u64>,
    pub business: BusinessView<'a>,
}

pub(crate) struct EnterpriseView<'a> {
    pub business: BusinessView<'a>,
    pub cash: i64,
    pub inventory: Map<u32, i64>,
}

// 策略异常由适配器保留。价格钩子沿用撮合接口的字符串错误。
pub(crate) trait Policy {
    type Error: From<String>;
    fn custom(&self) -> Result<bool, Self::Error>;
    fn noisy_entities(&self, n: u32) -> Result<Vec<u32>, Self::Error>;
    fn decide(&self, input: Decision<'_>) -> Result<Declarations, Self::Error>;
    fn regulate(
        &self,
        tick: u32,
        mi: &Map<u32, i64>,
        gov: &Map<String, i64>,
        tax: (i64, i64),
        bank: u32,
        government: u32,
    ) -> Result<Declarations, Self::Error>;
    fn order_due(&self, ids: &[u64]) -> Result<Vec<u64>, Self::Error>;
    // 债务 ID -> (未偿余额, 债务人可用现金)。None 表示未挂载策略。
    fn order_debts(
        &self,
        debts: Map<u64, (i64, i64)>,
    ) -> Result<Option<Vec<(u64, i64)>>, Self::Error>;
    fn declare_bankruptcy(
        &self,
        states: Map<u32, EnterpriseView<'_>>,
    ) -> Result<Vec<u32>, Self::Error>;
    fn rank_goods(&self, ids: Vec<u32>) -> Result<Vec<u32>, Self::Error>;
    fn rank_orders(&self, ids: Vec<u64>) -> Result<Vec<u64>, Self::Error>;
    fn price(&self, a: i64, b: i64) -> Result<(i64, i64), String>;
    fn allocate(
        &self,
        mi: &Map<u32, i64>,
        validate: impl Fn(usize, &Proposal) -> Result<(), String>,
    ) -> Result<Vec<Proposal>, Self::Error>;
    fn admit(&self, proposal: &Proposal) -> Result<bool, Self::Error>;
}
