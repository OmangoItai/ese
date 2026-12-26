use crate::{
    decode, error, market::Groups, plan, runtime::*, views, Declarations, Fill, Json, Order,
    Program, Res,
};
use serde_json::{json, Map};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::{Arc, Mutex};

pub type Signal = (bool, bool);
pub(crate) struct Native<'a> {
    pub program: &'a dyn Program,
    pub central: bool,
    pub current: Option<&'a State>,
    pub pending: Mutex<Option<Signal>>,
    published: Mutex<Option<(Json, Plan)>>,
}

impl<'a> Native<'a> {
    pub fn new(program: &'a dyn Program, central: bool) -> Self {
        Self {
            program,
            central,
            current: None,
            pending: Mutex::new(None),
            published: Mutex::new(None),
        }
    }
    pub fn has(&self, name: &str) -> bool {
        self.program.entries().contains(&name)
    }
    fn call(&self, entry: &'static str, args: Vec<Json>) -> Res<Json> {
        self.program
            .invoke(&mut Context::new(self, entry), entry, args)
    }
    fn submit(
        &self,
        entry: &'static str,
        name: &str,
        args: Vec<Json>,
        plan: Plan,
    ) -> Res<Submission> {
        let mut ctx = Context::new(self, entry);
        ctx.plan = Some(plan);
        let result = self.program.invoke(&mut ctx, name, args)?;
        let interval = decode(result).map_err(|_| "next_tick 必须是正 u32")?;
        Ok(Submission {
            edits: ctx.plan.take().unwrap().finish(),
            interval,
        })
    }
}

pub struct Context<'a> {
    host: &'a Native<'a>,
    pub entry: &'static str,
    plan: Option<Plan>,
    market: Option<(&'a Groups<&'a Order>, &'a State)>,
    pub(crate) resume: bool,
    pub(crate) saves: Vec<String>,
    pub(crate) edited: Option<Json>,
    pub(crate) control_version: Option<&'a str>,
    pub(crate) switched: Option<Box<State>>,
}

impl<'a> Context<'a> {
    pub(crate) fn new(host: &'a Native<'a>, entry: &'static str) -> Self {
        Self {
            host,
            entry,
            plan: None,
            market: None,
            resume: false,
            saves: vec![],
            edited: None,
            control_version: None,
            switched: None,
        }
    }
    pub fn precision(&self, key: &str) -> Res<u32> {
        let state = self
            .switched
            .as_deref()
            .or(self.host.current)
            .ok_or("缺少运行状态")?;
        let (p, r) = state.precisions();
        match key {
            "p" => Ok(p),
            "r" => Ok(r),
            _ => Err("precision 须为 p 或 r".into()),
        }
    }
    pub fn edit_state(&mut self, state: Json) -> Res<()> {
        if !self.control() {
            return Err("仅 P0 可编辑状态".into());
        }
        self.edited = Some(state);
        Ok(())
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
    pub fn global(&self, edited: Option<Json>) -> Res<crate::Published> {
        if !self.macro_entry() && !self.control() {
            return Err(format!("{} 无权读取 kernel.gi", self.entry));
        }
        let published = if let Some(value) = edited {
            Arc::new(decode(value)?)
        } else {
            self.switched
                .as_deref()
                .or(self.host.current)
                .ok_or("缺少运行状态")?
                .global_info()
        };
        Ok(crate::Published::new(published))
    }
    fn signal(&mut self, args: &[Json], kw: &Map<String, Json>) -> Res<Json> {
        if matches!(self.entry, "decide" | "pricing" | "lending") {
            return Err("无模式切换权限".into());
        }
        let (mode, pending) = match args {
            [mode] if kw.len() == 1 => (mode, kw.get("pending").ok_or("缺少 pending")?),
            [mode, pending] if kw.is_empty() => (mode, pending),
            [] if kw.len() == 2 => (
                kw.get("mode").ok_or("缺少 mode")?,
                kw.get("pending").ok_or("缺少 pending")?,
            ),
            _ => return Err("switch 需要目标模式及 pending".into()),
        };
        let central = match mode.as_str() {
            Some("central") => true,
            Some("market") => false,
            _ => return Err("切换模式无效".into()),
        };
        let clear = match pending.as_str() {
            Some("cancel") => true,
            Some("keep") => false,
            _ => return Err("pending 须为 keep 或 cancel".into()),
        };
        let target = Native::new(self.host.program, central);
        target.custom()?;
        let mut pending = self.host.pending.lock().map_err(error)?;
        if pending.is_some_and(|s| s != (central, clear)) {
            return Err("同一生效轮次的模式切换冲突".into());
        }
        // P0 switches must already be visible to later statements in this same
        // function. Economic callbacks publish only a next-tick request.
        if self.control() && pending.is_none() && central != self.host.central {
            let version = self.control_version.ok_or("缺少 P0 运行版本")?;
            let mut state = if let Some(edited) = self.edited.take() {
                State::edited(&edited.to_string(), self.host)?
            } else {
                self.host.current.ok_or("缺少 P0 状态")?.clone()
            };
            state.mount(self.host, &target, version.into(), true, Some(clear))?;
            self.switched = Some(Box::new(state));
        }
        *pending = Some((central, clear));
        Ok(Json::Null)
    }
    fn quote(&self, method: &'static str, args: &[Json]) -> Res<Json> {
        let (groups, state) = self.market.ok_or("仅 market 可试算")?;
        let [buy, sell] = args else {
            return Err("试算需要两条原始挂单".into());
        };
        let group = &groups[usize::from(method == "lending")];
        let lookup = |row: &Json| {
            group
                .iter()
                .copied()
                .find(|o| row["order_id"] == o.order_id && views::order(o) == *row)
                .ok_or("只能使用本次 market 的原始挂单")
        };
        let (bid, ask) = (lookup(buy)?, lookup(sell)?);
        let (lo, hi) = Order::intersection(bid, ask);
        if bid.buyer_id == 0 || ask.seller_id == 0 || bid.good_id != ask.good_id || lo > hi {
            return Err("试算来源或价格区间错误".into());
        }
        let (n, d): (i64, i64) = if self.host.has(method) {
            let mut args = vec![
                views::subject(state.quote_subject(bid.buyer_id)),
                views::subject(state.quote_subject(ask.seller_id)),
            ];
            if method == "lending" {
                args.extend([buy.clone(), sell.clone()]);
            }
            let ratio = self.host.call(method, args)?;
            if ratio.is_null() {
                return Ok(Json::Null);
            }
            if ratio.is_number() {
                (decode(ratio)?, 1)
            } else {
                decode(ratio)?
            }
        } else {
            (1, 2)
        };
        if d <= 0 || n < 0 || n > d {
            return Err("试算比例超出 [0,1]".into());
        }
        Ok(json!(crate::fixed::round_even(
            i128::from(lo) * i128::from(d - n) + i128::from(hi) * i128::from(n),
            d.into()
        )))
    }
    pub fn call(&mut self, name: &str, args: &[Json], kw: &Map<String, Json>) -> Res<Json> {
        let state = self
            .switched
            .as_deref()
            .or(self.host.current)
            .ok_or("不在策略调用内")?;
        let (mi, gov, tax) = state.public_rules();
        let central = if self.control() {
            self.host
                .pending
                .lock()
                .map_err(error)?
                .map(|s| s.0)
                .unwrap_or(self.host.central)
        } else {
            self.host.central
        };
        match name {
            "kernel.tick" => Ok(json!(state.tick())),
            "kernel.mode" => Ok(json!(if central { "central" } else { "market" })),
            "kernel.subjects" => Ok(json!(self
                .plan
                .as_ref()
                .and_then(Plan::subjects)
                .as_deref()
                .unwrap_or_default())),
            "kernel.mi" => Ok(json!([mi, state.market_info()])),
            "kernel.gov" if !matches!(self.entry, "pricing" | "lending") => {
                let mut v = json!(gov);
                v["tax_ratio"] = json!(tax);
                Ok(v)
            }
            "kernel.good.getLabelById" | "kernel.good.getIdByLabel"
                if args.len() == 1 && !matches!(self.entry, "pricing" | "lending") =>
            {
                let id = decode(args[0].clone())?;
                let cat = state.catalogue();
                Ok(json!(if name.ends_with("LabelById") {
                    cat.labels_of(id)
                } else {
                    cat.goods_with_label(id)
                }))
            }
            "kernel.orders" if self.macro_entry() => {
                let frame = self.host.published.lock().map_err(error)?;
                Ok(frame.as_ref().ok_or("未绑定挂单")?.0.clone())
            }
            "kernel.pricing" => self.quote("pricing", args),
            "kernel.lending" => self.quote("lending", args),
            "kernel.switch" => self.signal(args, kw),
            "kernel.state" if self.control() => serde_json::to_value(state).map_err(error),
            "kernel.save_as" if self.control() && args.len() == 1 => {
                self.saves.push(decode(args[0].clone())?);
                Ok(Json::Null)
            }
            "kernel.run" if self.entry == "interrupt" && args.is_empty() && kw.is_empty() => {
                self.resume = true;
                Ok(Json::Null)
            }
            "kernel.plan" if self.macro_entry() => {
                if self.plan.is_none() {
                    let frame = self.host.published.lock().map_err(error)?;
                    self.plan = Some(frame.as_ref().ok_or("未绑定全局计划")?.1.clone());
                }
                Ok(Json::Null)
            }
            method if method.starts_with("plan.") => plan::call(
                self.plan.as_mut().ok_or("没有计划权限")?,
                method,
                args,
                kw,
                matches!(self.entry, "decide" | "allocate"),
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
    fn observe(&self, state: &State) -> Res<()> {
        let input = state.macro_orders();
        let view = |rows: &[&Order]| rows.iter().map(|o| views::order(o)).collect::<Vec<_>>();
        let orders =
            json!({"goods":view(&input[0]),"loans":view(&input[1]),"labor":view(&input[2])});
        *self.published.lock().map_err(error)? = Some((orders, state.macro_plan()));
        Ok(())
    }
    fn custom(&self) -> Res<bool> {
        let required = if self.central { "allocate" } else { "market" };
        if !self.has(required) {
            return Err(format!("当前模式缺少必需入口 {required}"));
        }
        Ok(self.central)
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
    fn decide(&self, slot: usize, mut inputs: Vec<Decision<'_>>, plan: Plan) -> Res<Submission> {
        let (name, _, _, mode) = self.program.decisions()[slot];
        let view = if mode == "once" {
            let mut view = json!({});
            for d in inputs {
                let id = d.entity;
                view[id.to_string()] = views::subject(d);
            }
            view
        } else {
            views::subject(inputs.pop().ok_or("主体域为空")?)
        };
        self.submit("decide", name, vec![view], plan)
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
            let rules: Rules = decode(self.call("regulate", vec![])?)?;
            (rules.tax_ratio, rules.gov_next)
        } else {
            let (_, gov, tax) = self.current.ok_or("缺少生效规则")?.public_rules();
            (tax, gov.clone())
        };
        Ok(Declarations {
            bank_id,
            government_id,
            tax_ratio,
            gov_next: gov_next.into_iter().collect(),
        })
    }
    fn order_due(&self, ids: &[u64]) -> Res<Vec<u64>> {
        if self.has("order_due") {
            decode(self.call("order_due", vec![json!(ids)])?)
        } else {
            let mut sorted = ids.to_vec();
            sorted.sort_unstable();
            Ok(sorted)
        }
    }
    fn order_debts(&self, debts: BTreeMap<u64, (i64, i64)>) -> Res<Option<Vec<(u64, i64)>>> {
        if !self.has("order_debts") {
            return Ok(None);
        }
        let mut info = json!({});
        for (&id, &(outstanding, cash)) in &debts {
            info[id.to_string()] = json!({"outstanding":outstanding,"cash":cash});
        }
        Ok(Some(decode(self.call(
            "order_debts",
            vec![json!(debts.keys().copied().collect::<Vec<_>>()), info],
        )?)?))
    }
    fn declare_bankruptcy(
        &self,
        cases: BTreeMap<u32, EnterpriseView<'_>>,
    ) -> Res<(Vec<u32>, Vec<Liquidation>)> {
        if !self.has("declare_bankruptcy") {
            return Ok((vec![], vec![]));
        }
        let out = self.call("declare_bankruptcy", vec![json!(cases)])?;
        if out[0].is_array() {
            decode(out)
        } else {
            // Earlier strategies returned just the newly bankrupt IDs.
            Ok((decode(out)?, vec![]))
        }
    }
    fn market(&self, input: &Groups<&Order>, state: &Arc<State>) -> Res<Groups<Fill>> {
        let mut ctx = Context::new(self, "market");
        ctx.market = Some((input, state));
        let result = self.program.invoke(&mut ctx, "market", vec![])?;
        let rows: Groups<Json> = decode(result)?;
        let mut fills: Groups<Fill> = Default::default();
        for (from, to) in rows.into_iter().zip(fills.iter_mut()) {
            for row in from {
                let fill: Fill = decode(row.clone())?;
                if json!(fill) != row {
                    return Err("market 拟成交含无效字段".into());
                }
                to.push(fill);
            }
        }
        Ok(fills)
    }
    fn allocate(&self, plan: Plan) -> Res<Submission> {
        self.submit("allocate", "allocate", vec![], plan)
    }
    fn admit(&self, proposal: &Proposal) -> Res<bool> {
        decode(self.call("admit", vec![json!(proposal)])?)
    }
}
