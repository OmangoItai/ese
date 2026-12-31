use crate::workspace::{View, Workspace};
use crate::{
    actual::Units,
    decode, error,
    input::{read, view},
    market::Groups,
    orders::OpenOrders,
    plan,
    runtime::*,
    values::{Keywords, Value, V},
    views, Declarations, Fill, GoodsCatalogue, Json, Order, Program, Res,
};
use std::sync::{Arc, Mutex};
use std::{
    cell::RefCell,
    collections::{BTreeMap, BTreeSet},
    rc::Rc,
};

pub type Signal = (bool, bool);

// These are stable for all business callbacks during one tick. The state itself
// moves into advance; no caller retains a rollback image while it is running.
struct Public {
    tick: u32,
    precision: (u32, u32),
    catalogue: Arc<GoodsCatalogue>,
    prices: BTreeMap<u32, i64>,
    gov: BTreeMap<String, i64>,
    tax: (i64, i64),
    market: Arc<Market>,
    global: Arc<Global>,
}
impl Public {
    fn new(state: &State) -> Self {
        let (prices, gov, tax) = state.public_rules();
        Self {
            tick: state.tick(),
            precision: state.precisions(),
            catalogue: state.catalogue(),
            prices: prices.clone(),
            gov: gov.clone(),
            tax,
            market: state.shared_market(),
            global: state.global_info(),
        }
    }
}
pub(crate) struct Native<'a> {
    pub program: &'a dyn Program,
    pub(crate) constants: Option<&'a crate::actual::Constants>,
    pub actual: bool,
    pub allocate_mode: bool,
    pub pending: Mutex<Option<Signal>>,
    public: Option<Public>,
    published: Mutex<Option<(Arc<OpenOrders>, Plan)>>,
    stage: Mutex<&'static str>,
}
impl<'a> Native<'a> {
    pub fn new(program: &'a dyn Program, allocate_mode: bool) -> Self {
        Self {
            program,
            constants: None,
            actual: false,
            allocate_mode,
            pending: Mutex::new(None),
            public: None,
            published: Mutex::new(None),
            stage: Mutex::new("P0"),
        }
    }
    pub fn bind(&mut self, state: &State) {
        self.public = Some(Public::new(state))
    }
    fn units(&self) -> Option<Units> {
        self.actual.then(|| {
            let (p, r) = self.public.as_ref().expect("策略调用前绑定世界").precision;
            Units(p, r)
        })
    }
    fn project(&self, record: &'static str, value: Value) -> Value {
        match self.units() {
            Some(u) => u.view(record, value),
            None => value,
        }
    }
    pub fn stage(&self) -> &'static str {
        *self.stage.lock().unwrap_or_else(|p| p.into_inner())
    }
    pub fn has(&self, name: &str) -> bool {
        self.program.entries().contains(&name)
    }
    fn call(&self, entry: &'static str, args: Vec<Value>) -> V {
        self.program
            .invoke(&mut Context::new(self, entry), entry, args)
    }
    fn submit(
        &self,
        entry: &'static str,
        name: &str,
        args: Vec<Value>,
        plan: Plan,
    ) -> Res<Submission> {
        let mut ctx = Context::new(self, entry);
        ctx.plan = Some(plan);
        let result = self.program.invoke(&mut ctx, name, args)?;
        let interval = read(&result).map_err(|_| "next_tick 必须是正 u32")?;
        let (edits, clear_orders) = ctx.plan.take().unwrap().finish();
        Ok(Submission {
            edits,
            clear_orders,
            interval,
        })
    }
}
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub(crate) enum Action {
    Skip,
    Continue,
    Pause,
    Stop,
}

pub struct Context<'a> {
    host: &'a Native<'a>,
    pub entry: &'static str,
    plan: Option<Plan>,
    market: Option<&'a State>,
    pub(crate) action: Option<Action>,
    pub(crate) saves: Vec<String>,
    pub(crate) control_version: Option<&'a str>,
    pub(crate) working: Option<Rc<RefCell<Workspace>>>,
}
impl<'a> Context<'a> {
    pub(crate) fn new(host: &'a Native<'a>, entry: &'static str) -> Self {
        Self {
            host,
            entry,
            plan: None,
            market: None,
            action: (entry == "terminate").then_some(Action::Stop),
            saves: vec![],
            control_version: None,
            working: None,
        }
    }
    fn public(&self) -> Res<&Public> {
        self.host
            .public
            .as_ref()
            .ok_or_else(|| "不在策略调用内".into())
    }
    pub fn precision(&self, key: &str) -> Res<u32> {
        let (p, r) = match self.working.as_deref() {
            Some(s) => s.borrow().state.precisions(),
            None => self.public()?.precision,
        };
        match key {
            "p" => Ok(p),
            "r" => Ok(r),
            _ => Err("precision 须为 p 或 r".into()),
        }
    }
    pub fn project(&self, record: &'static str, value: Value) -> V {
        self.project_edited(record, value, None)
    }
    pub fn project_edited(&self, record: &'static str, value: Value, state: Option<&Value>) -> V {
        if self.host.actual {
            let units = match state {
                Some(s) => Units::for_edit(s)?,
                None => Units(self.precision("p")?, self.precision("r")?),
            };
            return Ok(units.view(record, value));
        }
        Ok(value)
    }
    pub fn constant(&self, slot: usize, rate: bool, explicit: bool) -> Option<Value> {
        if !explicit && !self.host.actual {
            return None;
        }
        let (n, d) = self.host.constants?.get(slot, rate)?;
        Some(self.fixed(n, d))
    }
    pub fn fixed(&self, n: i64, precision: u32) -> Value {
        if self.host.actual {
            Value::Fixed(n, precision)
        } else {
            Value::Int(n.into())
        }
    }
    pub fn has_edits(&self) -> bool {
        self.working
            .as_ref()
            .is_some_and(|work| work.borrow().edits.is_dirty())
    }
    pub fn editable(&self) -> V {
        Ok(View::root(self.working.as_ref().ok_or("仅 P0 可编辑状态")?))
    }
    fn control(&self) -> bool {
        matches!(self.entry, "interrupt" | "terminate" | "condition")
    }
    fn macro_entry(&self) -> bool {
        matches!(
            self.entry,
            "allocate"
                | "market"
                | "regulate"
                | "admit"
                | "order_due"
                | "order_debts"
                | "declare_bankruptcy"
        )
    }

    pub fn global(&self, edited: Option<Json>) -> V {
        if !self.macro_entry() && !self.control() {
            return Err(format!("{} 无权读取 kernel.gi", self.entry));
        }
        let data = if let Some(v) = edited {
            Arc::new(decode(v)?)
        } else if let Some(s) = self.working.as_deref() {
            s.borrow().state.global_info()
        } else {
            self.public()?.global.clone()
        };
        Ok(crate::information::published(crate::Published::new(data)))
    }
    fn signal(&mut self, args: &[Value], kw: &Keywords) -> V {
        if matches!(self.entry, "decide" | "pricing" | "lending" | "kind") {
            return Err("无模式切换权限".into());
        }
        let get = |k: &str| kw.iter().find(|(key, _)| key == k).map(|(_, v)| v);
        let (mode, pending) = match args {
            [mode] if kw.len() == 1 => (mode, get("pending").ok_or("缺少 pending")?),
            [mode, pending] if kw.is_empty() => (mode, pending),
            [] if kw.len() == 2 => (
                get("mode").ok_or("缺少 mode")?,
                get("pending").ok_or("缺少 pending")?,
            ),
            _ => return Err("switch 需要目标模式及 pending".into()),
        };
        let allocate_mode = match read::<String>(mode)?.as_str() {
            "allocate" => true,
            "market" => false,
            _ => return Err("切换模式无效".into()),
        };
        let clear = match read::<String>(pending)?.as_str() {
            "cancel" => true,
            "keep" => false,
            _ => return Err("pending 须为 keep 或 cancel".into()),
        };
        let target = Native::new(self.host.program, allocate_mode);
        target.is_allocate()?;
        let mut pending = self.host.pending.lock().map_err(error)?;
        if pending.is_some_and(|s| s != (allocate_mode, clear)) {
            return Err("同一生效轮次的模式切换冲突".into());
        }
        if self.control() && pending.is_none() && allocate_mode != self.host.allocate_mode {
            let version = self.control_version.ok_or("缺少 P0 运行版本")?;
            let mut work = self.working.as_ref().ok_or("缺少 P0 状态")?.borrow_mut();
            let Workspace { state, edits } = &mut *work;
            edits.before_switch(state)?;
            state.mount(self.host, &target, version.into(), true, Some(clear))?;
            edits.switched(state, clear)?;
        }
        *pending = Some((allocate_mode, clear));
        Ok(Value::None)
    }
    fn orders(&self) -> Res<Arc<OpenOrders>> {
        Ok(self
            .host
            .published
            .lock()
            .map_err(error)?
            .as_ref()
            .ok_or("未绑定挂单")?
            .0
            .clone())
    }
    fn quote(&self, method: &'static str, args: &[Value]) -> V {
        let state = self.market.ok_or("仅 market 可试算")?;
        let [buy, sell] = args else {
            return Err("试算需要两条原始挂单".into());
        };
        let group = usize::from(method == "lending");
        let frame = self.orders()?;
        let bid = views::original(&frame, group, buy)?;
        let ask = views::original(&frame, group, sell)?;
        let (lo, hi) = Order::intersection(bid, ask);
        if bid.buyer_id == 0 || ask.seller_id == 0 || bid.good_id != ask.good_id || lo > hi {
            return Err("试算来源或价格区间错误".into());
        }
        let (n, d): (i64, i64) = if self.host.has(method) {
            let subject = |id, i| match self.host.program.fields(method, i) {
                Some([]) => Ok(Value::None),
                selected => self.project(
                    "Subject",
                    views::subject(state.selected_subject(id, SubjectFields::new(selected)))?,
                ),
            };
            let mut args = vec![subject(bid.buyer_id, 0)?, subject(ask.seller_id, 1)?];
            if method == "lending" {
                args.extend([buy.clone(), sell.clone()]);
            }
            let ratio = self.host.call(method, args)?;
            match ratio {
                Value::None => return Ok(Value::None),
                Value::Int(_) => (read(&ratio)?, 1),
                _ => read(&ratio)?,
            }
        } else {
            (1, 2)
        };
        if d <= 0 || n < 0 || n > d {
            return Err("试算比例超出 [0,1]".into());
        }
        let price = Value::Int(crate::fixed::round_even(
            i128::from(lo) * i128::from(d - n) + i128::from(hi) * i128::from(n),
            d.into(),
        ));
        match self.host.units() {
            Some(u) => u.scalar(crate::units::Field::Quote, Some(bid.good_id), price, false),
            None => Ok(price),
        }
    }
    pub fn add(&mut self, batch: Value, instruction: plan::DirectInstruction) -> V {
        instruction.add(
            self.plan.as_mut().ok_or("没有计划权限")?,
            batch,
            self.host.units(),
        )
    }

    pub fn call(&mut self, name: &str, args: &[Value], kw: &Keywords) -> V {
        if name == "kernel.switch" {
            return self.signal(args, kw);
        }
        let work = self.working.as_ref().map(|w| w.borrow());
        let working = work.as_ref().map(|w| &w.state);
        match name {
            "kernel.tick" => Ok(Value::Int(
                match working {
                    Some(s) => s.tick(),
                    None => self.public()?.tick,
                }
                .into(),
            )),
            "kernel.mode" => Ok(Value::str(
                if working
                    .map(State::is_allocate)
                    .unwrap_or(self.host.allocate_mode)
                {
                    "allocate"
                } else {
                    "market"
                },
            )),
            "kernel.subjects" => view(
                self.plan
                    .as_ref()
                    .and_then(Plan::subjects)
                    .as_deref()
                    .unwrap_or_default(),
            ),
            "kernel.mi" => {
                let (prices, fields) = match working {
                    Some(state) => (state.public_rules().0, state.market_info()),
                    None => {
                        let p = self.public()?;
                        (&p.prices, p.market.as_ref())
                    }
                };
                self.project(
                    "mi",
                    Value::Market {
                        prices: view(prices)?.into(),
                        fields: view(fields)?.into(),
                    },
                )
            }
            "kernel.gov" if !matches!(self.entry, "pricing" | "lending") => {
                let (gov, tax) = match working {
                    Some(state) => {
                        let (_, g, t) = state.public_rules();
                        (g, t)
                    }
                    None => {
                        let p = self.public()?;
                        (&p.gov, p.tax)
                    }
                };
                let mut rows = gov
                    .iter()
                    .map(|(k, v)| (Value::str(k), Value::Int((*v).into())))
                    .collect::<Vec<_>>();
                rows.push((Value::str("tax_ratio"), view(&tax)?));
                Ok(Value::View(rows.into()))
            }
            "kernel.good.getLabelById" | "kernel.good.getIdByLabel"
                if args.len() == 1 && !matches!(self.entry, "pricing" | "lending") =>
            {
                let id = read(&args[0])?;
                let cat = match working {
                    Some(s) => s.catalogue(),
                    None => self.public()?.catalogue.clone(),
                };
                let rows = if name.ends_with("LabelById") {
                    cat.labels_of(id)
                } else {
                    cat.goods_with_label(id)
                };
                Ok(Value::list(
                    rows.iter().map(|i| Value::Int((*i).into())).collect(),
                ))
            }
            "kernel.orders" if self.macro_entry() => {
                Ok(views::orders(self.orders()?, self.host.units()))
            }
            "kernel.orders.clear" => {
                if !args.is_empty()
                    || !kw.is_empty()
                    || !self.host.allocate_mode
                    || self.entry != "allocate"
                {
                    return Err("仅本次 allocate 回调可调用 kernel.orders.clear()".into());
                }
                self.plan.as_mut().ok_or("没有计划权限")?.clear_orders()?;
                Ok(Value::None)
            }
            "kernel.pricing" => self.quote("pricing", args),
            "kernel.lending" => self.quote("lending", args),
            "kernel.save_as" if self.control() && args.len() == 1 && kw.is_empty() => {
                self.saves.push(read(&args[0])?);
                Ok(Value::None)
            }
            "kernel.run" | "kernel.pause" | "kernel.stop"
                if matches!(self.entry, "interrupt" | "terminate")
                    && args.is_empty()
                    && kw.is_empty() =>
            {
                let action = match name {
                    "kernel.run" => Action::Continue,
                    "kernel.pause" => Action::Pause,
                    _ => Action::Stop,
                };
                if self.action.is_some_and(|previous| previous != action) {
                    return Err("同一控制函数的暂停、继续或终止请求冲突".into());
                }
                self.action = Some(action);
                Ok(Value::None)
            }
            "kernel.plan" if self.macro_entry() => {
                if self.plan.is_none() {
                    self.plan = Some(
                        self.host
                            .published
                            .lock()
                            .map_err(error)?
                            .as_ref()
                            .ok_or("未绑定全局计划")?
                            .1
                            .clone(),
                    );
                }
                Ok(Value::Plan)
            }
            method if method.starts_with("plan.") => plan::call(
                self.plan.as_mut().ok_or("没有计划权限")?,
                method,
                args,
                kw,
                self.host.units(),
            ),
            _ => Err(format!("{} 无权调用或不支持 {name}", self.entry)),
        }
    }
}

impl Policy for Native<'_> {
    type Error = String;
    fn pending_switch(&self) -> Res<Option<Signal>> {
        Ok(*self.pending.lock().map_err(error)?)
    }
    fn phase(&self, stage: &'static str) {
        *self.stage.lock().unwrap_or_else(|p| p.into_inner()) = stage;
    }
    fn has_order_due(&self) -> bool {
        self.has("order_due")
    }
    fn has_order_debts(&self) -> bool {
        self.has("order_debts")
    }
    fn has_declare_bankruptcy(&self) -> bool {
        self.has("declare_bankruptcy")
    }
    fn observe(&self, state: &State) -> Res<()> {
        *self.published.lock().map_err(error)? =
            Some((Arc::new(state.macro_orders()), state.macro_plan()));
        Ok(())
    }
    fn is_allocate(&self) -> Res<bool> {
        let required = if self.allocate_mode {
            "allocate"
        } else {
            "market"
        };
        if !self.has(required) {
            return Err(format!("当前模式缺少必需入口 {required}"));
        }
        Ok(self.allocate_mode)
    }
    fn same_decision(&self, _: &Self, slot: Option<usize>, old: Option<usize>) -> Res<bool> {
        Ok(slot == old)
    }
    fn decision_scopes(
        &self,
        count: u32,
        labels: &BTreeMap<u32, Vec<u32>>,
    ) -> Res<Vec<DecisionScope>> {
        let mut entities = BTreeMap::new();
        let mut rules = BTreeMap::<u32, Vec<usize>>::new();
        let priority: BTreeMap<u32, u64> = self.program.priority().iter().copied().collect();
        for (slot, (_, entity, tags, _)) in self.program.decisions().iter().enumerate() {
            if let Some(e) = entity {
                if *e == 0 || *e >= count || entities.insert(*e, slot).is_some() {
                    return Err(format!("专属主体 {e} 无效或重复"));
                }
            } else {
                for &label in *tags {
                    rules.entry(label).or_default().push(slot);
                }
            }
        }
        let mut scopes = vec![];
        let mut groups = BTreeMap::<usize, Vec<u32>>::new();
        let mut ids: BTreeSet<_> = entities.keys().copied().collect();
        if !rules.is_empty() {
            ids.extend(labels.keys().copied());
        }
        for id in ids {
            let slot = if let Some(&slot) = entities.get(&id) {
                slot
            } else {
                let matched: Vec<_> = labels[&id]
                    .iter()
                    .filter_map(|tag| rules.get(tag).map(|slots| (tag, slots)))
                    .collect();
                let mut candidates: BTreeSet<_> = matched
                    .iter()
                    .flat_map(|(_, slots)| slots.iter().copied())
                    .collect();
                if candidates.is_empty() {
                    continue;
                }
                if candidates.len() > 1 {
                    let mut highest = 0;
                    for (tag, slots) in matched {
                        let &p = priority
                            .get(tag)
                            .ok_or_else(|| format!("主体 {id} 标签 {tag} 缺少 priority"))?;
                        if p > highest {
                            candidates.clear();
                            highest = p;
                        }
                        if p == highest {
                            candidates.extend(slots);
                        }
                    }
                    if candidates.len() != 1 {
                        return Err(format!("主体 {id} 的挂载项 priority 并列最高"));
                    }
                }
                *candidates.first().unwrap()
            };
            if self.program.decisions()[slot].3 == "once" {
                groups.entry(slot).or_default().push(id);
            } else {
                scopes.push(DecisionScope {
                    slot,
                    members: vec![id],
                });
            }
        }
        scopes.extend(
            groups
                .into_iter()
                .map(|(slot, members)| DecisionScope { slot, members }),
        );
        Ok(scopes)
    }

    fn decision_fields(&self, slot: usize) -> SubjectFields {
        let name = self.program.decisions()[slot].0;
        SubjectFields::new(self.program.fields(name, 0))
    }

    fn decide(&self, slot: usize, mut inputs: Vec<Decision<'_>>, plan: Plan) -> Res<Submission> {
        let (name, _, _, mode) = self.program.decisions()[slot];
        let input = if inputs.is_empty() {
            Value::None
        } else if mode == "once" {
            let mut rows = Vec::with_capacity(inputs.len());
            for d in inputs {
                rows.push((Value::Int(d.entity.into()), views::subject(d)?));
            }
            Value::Indexed(rows.into())
        } else {
            views::subject(inputs.pop().ok_or("主体域为空")?)?
        };
        let record = if mode == "once" {
            "Subjects"
        } else {
            "Subject"
        };
        self.submit("decide", name, vec![self.project(record, input)], plan)
    }
    fn regulate(&self, _: u32, bank_id: u32, government_id: u32) -> Res<Declarations> {
        let (tax_ratio, gov_next) = if self.has("regulate") {
            #[derive(serde::Deserialize)]
            #[serde(deny_unknown_fields)]
            struct Rules {
                tax_ratio: (i64, i64),
                #[serde(default)]
                gov_next: BTreeMap<String, i64>,
            }
            let rules: Rules = read(&self.call("regulate", vec![])?)?;
            (rules.tax_ratio, rules.gov_next)
        } else {
            let p = self.public.as_ref().ok_or("缺少生效规则")?;
            (p.tax, p.gov.clone())
        };
        Ok(Declarations {
            bank_id,
            government_id,
            tax_ratio,
            gov_next: gov_next.into_iter().collect(),
        })
    }
    fn order_due(&self, orders: &[&Order]) -> Res<Vec<u64>> {
        let input = self.project("Orders", views::due_orders(orders));
        read(&self.call("order_due", vec![input])?)
    }
    fn order_debts(&self, debts: &[DueDebt]) -> Res<Option<Vec<(u64, i64)>>> {
        let input = if matches!(self.program.fields("order_debts", 0), Some([])) {
            Value::None
        } else {
            self.project("Debts", view(debts)?)
        };
        let result = self.call("order_debts", vec![input])?;
        match self.units() {
            Some(u) => Ok(Some(read(&u.store("Payments", &result)?)?)),
            None => Ok(Some(read(&result)?)),
        }
    }
    fn declare_bankruptcy(
        &self,
        cases: BTreeMap<u32, EnterpriseView<'_>>,
    ) -> Res<(Vec<u32>, Vec<Liquidation>)> {
        let input = if matches!(self.program.fields("declare_bankruptcy", 0), Some([])) {
            Value::None
        } else {
            view(&cases)?
        };
        let result = self.call("declare_bankruptcy", vec![self.project("Cases", input)])?;
        if matches!(&result,Value::Tuple(v) if matches!(v.first(),Some(Value::List(_)|Value::Tuple(_))))
            || matches!(&result,Value::List(v) if matches!(v.borrow().first(),Some(Value::List(_)|Value::Tuple(_))))
        {
            if let Some(units) = self.units() {
                let mut pair = result.unpack(2)?;
                let actions = pair[1]
                    .items()?
                    .iter()
                    .enumerate()
                    .map(|(i, row)| {
                        let Value::Str(kind) = row.attr("kind")? else {
                            return Err("无效的清算处置".into());
                        };
                        units
                            .store(&kind, row)
                            .map_err(|e| format!("liquidation[{i}]: {e}"))
                    })
                    .collect::<Res<_>>()?;
                pair[1] = Value::Tuple(actions);
                return read(&Value::Tuple(pair));
            }
            read(&result)
        } else {
            Ok((read(&result)?, vec![]))
        }
    }
    fn market(&self, state: &Arc<State>) -> Res<Groups<Fill>> {
        let mut ctx = Context::new(self, "market");
        ctx.market = Some(state);
        let result = self.program.invoke(&mut ctx, "market", vec![])?;
        crate::matches::decode(&result, self.units(), self.constants)
            .map_err(|e| format!("market 拟成交含无效字段 {e}"))
    }
    fn allocate(&self, plan: Plan) -> Res<Submission> {
        self.submit("allocate", "allocate", vec![], plan)
    }
    fn admit(&self, proposal: &Proposal) -> Res<bool> {
        read(&self.call(
            "admit",
            vec![self.project("Fill", views::approval(proposal))],
        )?)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicUsize, Ordering};

    struct Approver(AtomicUsize);
    impl Program for Approver {
        fn entries(&self) -> &'static [&'static str] {
            &["admit"]
        }
        fn decisions(&self) -> &'static [crate::Rule] {
            &[]
        }
        fn priority(&self) -> &'static [(u32, u64)] {
            &[]
        }
        fn macros(&self) -> &'static [crate::Macro] {
            &[]
        }
        fn invoke(&self, _: &mut Context<'_>, name: &str, args: Vec<Value>) -> V {
            assert_eq!(name, "admit");
            let index = self.0.fetch_add(1, Ordering::Relaxed);
            assert_eq!(args[0].attr("qty")?.integer()?, index as i128 + 1);
            Ok(Value::Bool(index % 2 == 0))
        }
    }
    fn approvals(n: usize) {
        let strategy = Approver(AtomicUsize::new(0));
        let adapter = Native::new(&strategy, false);
        let start = std::time::Instant::now();
        let (_, allocs, bytes) = allocations::measure(|| {
            for i in 0..n {
                let fill = Proposal::direct(3, 4, 71, i as i64 + 1, 5);
                assert_eq!(adapter.admit(&fill).unwrap(), i % 2 == 0);
            }
        });
        assert_eq!(strategy.0.load(Ordering::Relaxed), n);
        eprintln!(
            "admit calls={n} elapsed={:?} allocations={allocs} bytes={bytes}",
            start.elapsed()
        );
        // One argument vector, one read-only handle and one requested key.
        assert!(allocs <= 3 * n);
    }
    #[test]
    fn approval_fields_and_dispatch() {
        approvals(5);
        let direct = views::approval(&Proposal::direct(3, 4, 71, 1, 5));
        assert!(direct.attr("ask_order").is_err());
        assert!(direct.assign(Value::str("price"), Value::Int(0)).is_err());
        let with_source = views::approval(
            &Fill {
                seller_id: 3,
                buyer_id: 4,
                good_id: 0,
                qty: 100,
                price: 1,
                ask_order: 7,
                bid_order: 8,
                duration: Some(5),
            }
            .into(),
        );
        assert_eq!(with_source.attr("duration").unwrap(), Value::Int(5));
        assert_eq!(with_source.attr("ask_order").unwrap(), Value::Int(7));
        assert_eq!(with_source.attr("bid_order").unwrap(), Value::Int(8));
    }
    #[test]
    #[ignore = "R4.1 release: native admission adapter"]
    fn native_admit_100k() {
        approvals(100_000)
    }
}
