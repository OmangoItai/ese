use super::*;
use pyo3::exceptions::PyValueError as Invalid;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap as Map;

// 市场撮合附带两张挂单；用户直接分配的记录没有挂单来源。
#[derive(Serialize)]
struct SourceOrders {
    ask_order: u64,
    bid_order: u64,
}

#[derive(Serialize)]
struct Proposal {
    seller_id: u32,
    buyer_id: u32,
    #[serde(flatten)]
    source: Option<SourceOrders>,
    good_id: u32,
    qty: i64,
    price: i64,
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

type Deposit = (u32, i64);
#[derive(Clone, Serialize, Deserialize)]
struct Pending {
    goods: i64,
    net: i64,
    tax: i64,
    deposits: [Deposit; 2],
    defaults: [bool; 2],
}

#[derive(Clone, Serialize, Deserialize)]
struct State {
    version: u32,
    tick: u32,
    bank: u32,
    government: u32,
    ledger: Ledger,
    book: OrderBook,
    clearing: ClearingTable,
    deposits: Map<u64, Deposit>,
    pending: Map<u64, Pending>,
    tax: (i64, i64),
    gov: Map<String, i64>,
    seed: u64,
    seq: u64,
    mi: Map<u32, i64>,
    strategy_version: String,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    custom: bool,
    labels: Map<u32, Vec<u32>>,
    initial: Map<u32, i128>,
    #[serde(skip)]
    moves: Vec<Move>,
}

fn invalid(e: impl ToString) -> PyErr {
    Invalid::new_err(e.to_string())
}
fn record<'p, T: Serialize>(py: Python<'p>, v: &T) -> PyResult<&'p PyAny> {
    py.import("json")?
        .call_method1("loads", (serde_json::to_string(v).map_err(invalid)?,))
}

impl State {
    fn transfer(&mut self, m: Move) -> PyResult<()> {
        self.ledger.apply(m).map_err(invalid)?;
        if m.qty > 0 {
            self.moves.push(m);
        }
        Ok(())
    }
    fn release(&mut self, o: Order) -> PyResult<()> {
        let (g, q) = self
            .deposits
            .remove(&o.order_id)
            .ok_or_else(|| invalid("缺少挂单定金"))?;
        self.transfer(Ledger::t1_unlist(o.seller_id.max(o.buyer_id), g, q))
    }
    fn split(&mut self, id: u64, qty: i64) -> PyResult<Deposit> {
        let left = self.book.get(id).ok_or_else(|| invalid("挂单不存在"))?.qty;
        let (g, q) = self
            .deposits
            .remove(&id)
            .ok_or_else(|| invalid("缺少挂单定金"))?;
        if qty <= 0 || qty > left {
            return Err(invalid("分摊量越界"));
        }
        let part = (q as i128 * qty as i128 / left as i128) as i64;
        if left > qty {
            self.deposits.insert(id, (g, q - part));
        }
        self.book.commit_reserve(id, left - qty);
        Ok((g, part))
    }
    fn clear(&mut self, policy: &PyAny) -> PyResult<Vec<u64>> {
        let ids = self.clearing.due_at(self.tick);
        let order: Vec<u64> = policy
            .call_method1("order_due", (ids.clone(),))?
            .extract()?;
        if !is_permutation_u64(&order, &ids) {
            return Err(invalid("order_due 必须返回到期 ID 排列"));
        }
        for &id in &order {
            let p = self
                .pending
                .remove(&id)
                .ok_or_else(|| invalid("缺少在途记录"))?;
            let idx = self.book.pos(id).ok_or_else(|| invalid("缺少成交单"))?;
            let o = self.book.orders.remove(idx);
            self.transfer(Ledger::t3_settle(o.buyer_id, o.good_id, p.goods))?;
            self.transfer(Ledger::t3_settle(o.seller_id, 0, p.net))?;
            for (i, e) in [o.seller_id, o.buyer_id].into_iter().enumerate() {
                if !p.defaults[i] {
                    let (g, q) = p.deposits[i];
                    self.transfer(Ledger::t1_unlist(e, g, q))?;
                    if o.seller_id != o.buyer_id || (i == 0 && !p.defaults[1]) {
                        self.ledger.bump_settled(e);
                    }
                }
            }
            self.clearing.remove(self.tick, id);
        }
        Ok(order)
    }
    fn decide(&mut self, py: Python, policy: &PyAny) -> PyResult<Declarations> {
        let mut all = Declarations::default();
        let mut views: Map<u32, Vec<&PyDict>> = Map::new();
        for o in &self.book.orders {
            let item = order_to_dict(py, o)?;
            for (i, e) in [o.seller_id, o.buyer_id].into_iter().enumerate() {
                if i == 1 && o.seller_id == e {
                    continue;
                }
                if e != 0 {
                    views.entry(e).or_default().push(item);
                }
            }
        }
        let noisy: Vec<u32> = policy
            .call_method1("noisy_entities", (self.ledger.n_entities(),))?
            .extract()?;
        for e in 1..self.ledger.n_entities() {
            let draw = if noisy.binary_search(&e).is_ok() {
                Some(self.draw()?)
            } else {
                None
            };
            let rows: Map<_, _> = self.ledger.entries(e).into_iter().collect();
            let ret = policy.call_method1(
                "decide",
                (
                    e,
                    self.tick,
                    rows,
                    views.remove(&e).unwrap_or_default(),
                    self.mi.clone(),
                    self.gov.clone(),
                    self.tax,
                    draw,
                ),
            )?;
            let ds = parse_decide(ret, self.tick)?;
            if ds.listings.iter().any(|l| l.seller_id.max(l.buyer_id) != e) {
                return Err(invalid("只能为自己挂单"));
            }
            for &id in &ds.cancels {
                let o = self.book.get(id).ok_or_else(|| invalid("撤单不存在"))?;
                if o.status != OrderStatus::Open || o.seller_id.max(o.buyer_id) != e {
                    return Err(invalid("只能撤自己的挂单"));
                }
            }
            all.listings.extend(ds.listings);
            all.cancels.extend(ds.cancels);
        }
        Ok(all)
    }
    fn list(&mut self, py: Python, policy: &PyAny, ds: Declarations) -> PyResult<usize> {
        for id in ds.cancels {
            let o = self.book.remove_open(id).map_err(invalid)?;
            self.release(o)?;
        }
        for (i, l) in ds.listings.iter().enumerate() {
            let e = l.seller_id.max(l.buyer_id);
            let (g, q): Deposit = policy
                .call_method1("deposit", (record(py, l)?,))?
                .extract()?;
            if q < 0 || (g != 0 && !self.book.catalogue.is_registered(g)) {
                return Err(invalid("定金商品或数量非法"));
            }
            if self.ledger.balance(Cell::new(e, g, HOLD)) < q {
                return Ok(ds.listings.len() - i);
            }
            let id = self.book.insert_open(*l, self.tick).map_err(invalid)?;
            self.transfer(Ledger::t1_list(e, g, q))?;
            self.deposits.insert(id, (g, q));
        }
        Ok(0)
    }
    fn custom_fills(&self, policy: &PyAny) -> PyResult<Vec<Proposal>> {
        let result = policy.call_method1("allocate", (self.mi.clone(),))?;
        let rows = result
            .downcast::<PyList>()
            .map_err(|_| invalid("allocate 必须返回 list[Fill]"))?;
        let n = self.ledger.n_entities();
        rows.iter()
            .enumerate()
            .map(|(i, row)| {
                let bad = || invalid(format!("allocate[{i}] 拟成交字段或取值非法"));
                let d = row.downcast::<PyDict>().map_err(|_| bad())?;
                if d.len() != 5 {
                    return Err(bad());
                }
                let field = |key: &str| -> PyResult<i64> {
                    let value = d.get_item(key)?.ok_or_else(bad)?;
                    if !value.is_exact_instance_of::<pyo3::types::PyLong>() {
                        return Err(bad());
                    }
                    value.extract().map_err(|_| bad())
                };
                let id = |key| u32::try_from(field(key)?).map_err(|_| bad());
                let seller_id = id("seller_id")?;
                let buyer_id = id("buyer_id")?;
                let good_id = id("good_id")?;
                let qty = field("qty")?;
                let price = field("price")?;
                if !(1..n).contains(&seller_id)
                    || !(1..n).contains(&buyer_id)
                    || good_id == 0
                    || qty <= 0
                    || price < 0
                    || qty.checked_mul(price).is_none()
                {
                    return Err(bad());
                }
                let duration = self
                    .book
                    .catalogue
                    .delivery_duration(good_id)
                    .map_err(invalid)?;
                self.tick.checked_add(duration).ok_or_else(bad)?;
                Ok(Proposal {
                    seller_id,
                    buyer_id,
                    good_id,
                    qty,
                    price,
                    source: None,
                })
            })
            .collect()
    }

    fn allocate(&self, policy: &PyAny) -> PyResult<Vec<Proposal>> {
        let ids = good_sequence(&self.book, None).map_err(invalid)?;
        let ranked: Vec<u32> = policy.call_method1("rank_goods", (ids,))?.extract()?;
        let mut fills = Vec::new();
        for g in good_sequence(&self.book, Some(&ranked)).map_err(invalid)? {
            let ids = candidate_ids(&self.book, g, None).map_err(invalid)?;
            let seq: Vec<u64> = policy.call_method1("rank_orders", (ids,))?.extract()?;
            let result = match_priced(&self.book, g, Some(&seq), self.tick, &mut vec![], |a, b| {
                let (n, d): (i64, i64) = policy
                    .call_method1("price", (a.qty, b.qty))
                    .and_then(|r| r.extract())
                    .map_err(|e| e.to_string())?;
                if n < 0 || n > d || d <= 0 {
                    return Err("价格比例超出范围".into());
                }
                let (lo, hi) = Order::intersection(a, b);
                Ok((lo as i128 + (hi as i128 - lo as i128) * n as i128 / d as i128) as i64)
            })
            .map_err(invalid)?;
            fills.extend(result.fills.into_iter().map(Proposal::from));
        }
        Ok(fills)
    }
}

fn totals(ledger: &Ledger) -> Map<u32, i128> {
    let mut sums = Map::new();
    for slot in ledger.rows.iter().flatten() {
        *sums.entry(slot.good_id).or_default() += slot.bal.iter().map(|&x| x as i128).sum::<i128>();
    }
    sums.retain(|_, v| *v != 0);
    sums
}
impl State {
    fn check(&self, full: bool) -> PyResult<()> {
        if full {
            let actual = totals(&self.ledger);
            for g in self.initial.keys().chain(actual.keys()) {
                if self.initial.get(g) != actual.get(g) {
                    return Err(invalid(format!(
                        "A2 good_id={g} 总量变化 {:?} -> {:?}",
                        self.initial.get(g),
                        actual.get(g)
                    )));
                }
            }
            for (e, row) in self.ledger.rows.iter().enumerate() {
                for slot in row {
                    if slot.bal.iter().any(|&x| x < 0)
                        || (e != 0 && (slot.bal[IN_TRANSIT] != 0 || slot.bal[GONE] != 0))
                    {
                        return Err(invalid(format!(
                            "A4 非法账格 entity={e} good_id={}",
                            slot.good_id
                        )));
                    }
                }
            }
        }
        let mut expected = Map::<u32, i128>::new();
        if self.pending.len() != self.clearing.len()
            || self.pending.len() + self.deposits.len() != self.book.len()
        {
            return Err(invalid("A3 订单与清算数量不符"));
        }
        for &(t, id) in self.clearing.entries() {
            let o = self
                .book
                .get(id)
                .ok_or_else(|| invalid(format!("A3 缺少订单 {id}")))?;
            let p = self
                .pending
                .get(&id)
                .ok_or_else(|| invalid(format!("A3 缺少在途记录 {id}")))?;
            if o.deleted_at != t
                || o.status != OrderStatus::Filled
                || p.goods > o.qty
                || p.net as i128 + p.tax as i128 > o.price_min as i128 * o.qty as i128
                || p.goods < 0
                || p.net < 0
                || p.tax < 0
                || (!p.defaults[0] && p.goods != o.qty)
                || (!p.defaults[1]
                    && p.net as i128 + p.tax as i128 != o.price_min as i128 * o.qty as i128)
            {
                return Err(invalid(format!("A3 订单 {id} 税后金额或商品不符")));
            }
            *expected.entry(o.good_id).or_default() += p.goods as i128;
            *expected.entry(0).or_default() += p.net as i128;
        }
        for (g, b) in self.ledger.entries(0) {
            *expected.entry(g).or_default() -= b[IN_TRANSIT] as i128;
        }
        for (g, diff) in expected {
            if diff != 0 {
                return Err(invalid(format!("A3 good_id={g} 在途差额 {diff}")));
            }
        }
        Ok(())
    }
}

#[pyclass]
pub(super) struct Engine {
    state: State,
    policy: PyObject,
    full: bool,
}
#[pymethods]
impl Engine {
    #[new]
    fn new(
        py: Python,
        view: &OrderBookView,
        policy: PyObject,
        seed: u64,
        version: String,
        labels: Map<u32, Vec<u32>>,
        full: bool,
    ) -> PyResult<Self> {
        let n = view.ledger.n_entities();
        if view.bank_id == 0
            || view.government_id == 0
            || view.bank_id >= n
            || view.government_id >= n
            || !view.book.is_empty()
            || labels.keys().any(|&e| e == 0 || e >= n)
        {
            return Err(invalid("初始世界或机构 ID 无效"));
        }
        let state = State {
            version: WORLD_VERSION,
            tick: 0,
            bank: view.bank_id,
            government: view.government_id,
            ledger: view.ledger.clone(),
            book: view.book.clone(),
            clearing: ClearingTable::new(),
            deposits: Map::new(),
            pending: Map::new(),
            tax: (0, 1),
            gov: Map::new(),
            seed,
            seq: 0,
            mi: Map::new(),
            strategy_version: version,
            custom: policy.as_ref(py).getattr("custom")?.extract()?,
            labels,
            initial: totals(&view.ledger),
            moves: vec![],
        };
        if state.tax.1 <= 0
            || state.tax.0 < 0
            || state.tax.0 > state.tax.1
            || state.bank == 0
            || state.government == 0
            || state.bank == state.government
            || state.bank.max(state.government) >= state.ledger.n_entities()
        {
            return Err(invalid("机构或税率无效"));
        }
        state.check(true)?;
        Ok(Self {
            state,
            policy,
            full,
        })
    }
    fn mount(&mut self, py: Python, policy: PyObject, version: String) -> PyResult<PyObject> {
        let custom: bool = policy.as_ref(py).getattr("custom")?.extract()?;
        if custom && !self.state.custom {
            let mut next = self.state.clone();
            // 只撤挂单余量，不动历史成交的担保和清算表。
            let orders = std::mem::take(&mut next.book.orders);
            next.book.expiry.clear();
            for order in orders {
                if order.status == OrderStatus::Open {
                    next.release(order)?;
                } else {
                    next.book.orders.push(order);
                }
            }
            next.check(self.full)?;
            self.state = next;
        }
        self.policy = policy;
        self.state.custom = custom;
        self.state.strategy_version = version;
        Ok(self.state.drain_moves(py))
    }
    fn snapshot(&self) -> PyResult<String> {
        serde_json::to_string(&self.state).map_err(invalid)
    }
    #[staticmethod]
    fn restore(
        py: Python,
        data: &str,
        policy: PyObject,
        version: String,
        full: bool,
    ) -> PyResult<Self> {
        let state: State = serde_json::from_str(data).map_err(invalid)?;
        if state.custom != policy.as_ref(py).getattr("custom")?.extract::<bool>()?
            || (state.custom && !state.deposits.is_empty())
        {
            return Err(invalid("存档与策略分配模式不一致"));
        }
        if state.version != WORLD_VERSION || version != state.strategy_version {
            return Err(invalid("世界或策略版本不一致"));
        }
        if state.tax.1 <= 0
            || state.tax.0 < 0
            || state.tax.0 > state.tax.1
            || state.bank == 0
            || state.government == 0
            || state.bank == state.government
            || state.bank.max(state.government) >= state.ledger.n_entities()
        {
            return Err(invalid("机构或税率无效"));
        }
        state.check(true)?;
        Ok(Self {
            state,
            policy,
            full,
        })
    }
    #[getter]
    fn tick(&self) -> u32 {
        self.state.tick
    }
    fn verify(&self) -> PyResult<()> {
        self.state.check(true)
    }
    fn balances(&self, e: u32) -> Vec<(u32, [i64; 4])> {
        self.state.ledger.entries(e)
    }
    fn counts(&self, e: u32) -> (u64, u64) {
        (
            self.state.ledger.settled_count(e),
            self.state.ledger.default_count(e),
        )
    }
    fn due_at(&self, t: u32) -> Vec<u64> {
        self.state.clearing.due_at(t)
    }
    fn run_tick(&mut self, py: Python) -> PyResult<PyObject> {
        let mut next = self.state.clone();
        let result = next.advance(py, self.policy.as_ref(py), self.full)?;
        self.state = next;
        Ok(result)
    }
}

fn splitmix64(mut z: u64) -> u64 {
    z = z.wrapping_add(0x9e3779b97f4a7c15);
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb);
    z ^ (z >> 31)
}

impl State {
    fn draw(&mut self) -> PyResult<u64> {
        let value = splitmix64(self.seed ^ splitmix64(self.tick as u64) ^ self.seq);
        self.seq = self
            .seq
            .checked_add(1)
            .ok_or_else(|| invalid("PRNG 序号溢出"))?;
        Ok(value)
    }

    fn advance(&mut self, py: Python, policy: &PyAny, full: bool) -> PyResult<PyObject> {
        let out = PyDict::new(py);
        out.set_item("tick", self.tick)?;
        let expired = if self.custom {
            vec![]
        } else {
            self.book.take_expired(self.tick)
        };
        out.set_item("expired", expired.len())?;
        for o in expired {
            self.release(o)?;
        }
        out.set_item("cleared_past", self.clear(policy)?)?;
        let ds = if self.custom {
            None
        } else {
            Some(self.decide(py, policy)?)
        };
        let rules = policy.call_method1(
            "regulate",
            (self.tick, self.mi.clone(), self.gov.clone(), self.tax),
        )?;
        let next = parse_gov_decl(rules, self.tick, self.bank, self.government)?;
        if next.tax_ratio.0 < 0 || next.tax_ratio.0 > next.tax_ratio.1 {
            return Err(invalid("税率超出范围"));
        }
        let fills = if let Some(ds) = ds {
            out.set_item("skipped", self.list(py, policy, ds)?)?;
            self.allocate(policy)?
        } else {
            out.set_item("skipped", 0)?;
            self.custom_fills(policy)?
        };
        out.set_item("proposed", fills.len())?;
        let mut stats = Map::<u32, (i128, i128)>::new();
        let accepted = pyo3::types::PyList::empty(py);
        for f in fills {
            if !policy
                .call_method1("admit", (record(py, &f)?,))?
                .extract::<bool>()?
            {
                continue;
            }
            let summary = self.trade(py, &f)?;
            accepted.append(summary)?;
            let (sum, n) = stats.entry(f.good_id).or_default();
            *sum += f.price as i128;
            *n += 1;
        }
        out.set_item("accepted", accepted)?;
        out.set_item("cleared_now", self.clear(policy)?)?;
        self.tax = next.tax_ratio;
        self.gov = next.gov_next.into_iter().collect();
        self.check(full)?;
        self.mi.clear();
        for (g, (sum, n)) in stats {
            let noise = self.draw()?;
            let mean = (sum / n) as i64;
            self.mi
                .insert(g, mean.saturating_add((noise % 3) as i64 - 1).max(0));
        }
        out.set_item("moves", self.drain_moves(py))?;
        self.tick = self
            .tick
            .checked_add(1)
            .ok_or_else(|| invalid("tick 溢出"))?;
        Ok(out.into())
    }
}

impl State {
    fn drain_moves(&mut self, py: Python) -> PyObject {
        let rows: Vec<_> = self
            .moves
            .drain(..)
            .map(|m| {
                (
                    m.kind.name(),
                    m.good_id,
                    (m.from.entity_id, STATE_NAMES[m.from.state]),
                    (m.to.entity_id, STATE_NAMES[m.to.state]),
                    m.qty,
                )
            })
            .collect();
        rows.into_py(py)
    }

    fn trade<'p>(&mut self, py: Python<'p>, f: &Proposal) -> PyResult<&'p PyDict> {
        let gross = f
            .qty
            .checked_mul(f.price)
            .filter(|&x| x >= 0)
            .ok_or_else(|| invalid("成交金额非法"))?;
        let (id, deposits) = if let Some(src) = &f.source {
            let id = self
                .book
                .fill_pair(src.ask_order, src.bid_order, f.qty, f.price, self.tick)
                .map_err(invalid)?;
            (
                id,
                [
                    self.split(src.ask_order, f.qty)?,
                    self.split(src.bid_order, f.qty)?,
                ],
            )
        } else {
            let duration = self
                .book
                .catalogue
                .delivery_duration(f.good_id)
                .map_err(invalid)?;
            let due = self
                .tick
                .checked_add(duration)
                .ok_or_else(|| invalid("结算 tick 溢出"))?;
            let id = self
                .book
                .spawn_filled(
                    f.seller_id,
                    f.buyer_id,
                    f.good_id,
                    f.qty,
                    f.price,
                    self.tick,
                    due,
                )
                .map_err(invalid)?;
            (id, [(0, 0); 2])
        };
        let due = self
            .book
            .get(id)
            .ok_or_else(|| invalid("缺少新成交单"))?
            .deleted_at;
        let mut defaults = [false; 2];
        let mut actual = [0; 2];
        for (i, (e, g, required)) in [(f.seller_id, f.good_id, f.qty), (f.buyer_id, 0, gross)]
            .into_iter()
            .enumerate()
        {
            let available = self.ledger.balance(Cell::new(e, g, HOLD)).min(required);
            self.transfer(Ledger::t2_fill(e, g, available))?;
            actual[i] = available;
            if available < required {
                defaults[i] = true;
                let paid = self
                    .ledger
                    .balance(Cell::new(self.bank, g, HOLD))
                    .min(required - available);
                self.transfer(Ledger::t5_compensate(self.bank, g, paid))?;
                actual[i] += paid;
            }
        }
        // 双方代偿完成后才回收，防止一方的抵押用于垫付同一笔的另一方。
        for (i, e) in [f.seller_id, f.buyer_id].into_iter().enumerate() {
            if defaults[i] {
                let (g, q) = deposits[i];
                self.transfer(Ledger::t5_recover(e, self.bank, g, q))?;
                if i == 0 || e != f.seller_id || !defaults[0] {
                    self.ledger.bump_default(e);
                }
            }
        }
        let tax = (actual[1] as i128 * self.tax.0 as i128 / self.tax.1 as i128) as i64;
        self.transfer(Ledger::t4_tax(self.government, tax))?;
        self.clearing.insert(due, id);
        self.pending.insert(
            id,
            Pending {
                goods: actual[0],
                net: actual[1] - tax,
                tax,
                deposits,
                defaults,
            },
        );
        let result = PyDict::new(py);
        result.set_item("order_id", id)?;
        result.set_item("due_at", due)?;
        result.set_item("tax", tax)?;
        result.set_item("price", f.price)?;
        result.set_item("qty", f.qty)?;
        result.set_item("shortfall", (f.qty - actual[0], gross - actual[1]))?;
        result.set_item("defaults", defaults.to_vec())?;
        Ok(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bank_funds_are_distinct_from_collateral() {
        let mut l = Ledger::new(4, 0);
        l.seed_add(1, 0, 20).unwrap();
        l.seed_add(2, 0, 75).unwrap();
        let before = totals(&l);
        l.apply(Ledger::t1_list(2, 0, 5)).unwrap();
        l.apply(Ledger::t2_fill(2, 0, 70)).unwrap();
        l.apply(Ledger::t5_compensate(1, 0, 20)).unwrap();
        assert_eq!(l.total_in_transit(0), 90);
        assert_eq!(l.states_of(1, 0), [0, 0, 0, 0]);
        l.apply(Ledger::t5_recover(2, 1, 0, 5)).unwrap();
        assert_eq!(l.states_of(1, 0), [5, 0, 0, 0]);
        l.apply(Ledger::t4_tax(1, 9)).unwrap();
        l.apply(Ledger::t3_settle(3, 0, 81)).unwrap();
        assert_eq!(l.states_of(3, 0), [81, 0, 0, 0]);
        assert_eq!(totals(&l), before);
    }

    #[test]
    fn overflow_never_debits_source() {
        let mut l = Ledger::new(3, 0);
        l.seed_add(1, 1, i64::MAX).unwrap();
        l.seed_add(2, 1, 1).unwrap();
        l.apply(Ledger::t2_fill(1, 1, i64::MAX)).unwrap();
        assert!(l.apply(Ledger::t2_fill(2, 1, 1)).is_err());
        assert_eq!(l.states_of(2, 1)[HOLD], 1);
        assert_eq!(l.total_in_transit(1), i64::MAX);
    }

    #[test]
    fn permutation_respects_multiplicity() {
        assert!(is_permutation_u64(&[1, 2, 1], &[1, 1, 2]));
        assert!(!is_permutation_u64(&[1, 2, 2], &[1, 1, 2]));
        assert!(!is_permutation(&[2, 2, 1], &[1, 1, 2]));
    }

    #[test]
    fn sparse_world_roundtrip_keeps_delivery_duration() {
        let mut w = World::new(3);
        w.catalogue_mut()
            .register_good(u32::MAX, &[u32::MAX], 42)
            .unwrap();
        w.catalogue_mut().register_good(1, &[u32::MAX], 1).unwrap();
        let bytes = encode_world(&w);
        let restored = decode_world(&bytes).unwrap();
        assert_eq!(
            restored.catalogue.goods_with_label(u32::MAX),
            &[1, u32::MAX]
        );
        assert_eq!(restored.catalogue.delivery_duration(u32::MAX), Ok(42));
        assert_eq!(encode_world(&restored), bytes);
    }
}
