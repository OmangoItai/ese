//! v9 分列保存人数与计薪进度。运行期间只持有企业的关系表。
use super::*;
use serde::ser::{SerializeMap, SerializeStruct, Serializer};

#[derive(Deserialize)]
pub(super) struct Records {
    definition: Arc<Definition>,
    debts: Map<u64, Debt>,
    next_debt: u64,
    bankrupt: Set<u32>,
    #[serde(default)]
    closed: Set<u32>,
    employment: Map<u32, Basket>,
    payroll: Vec<Pay>,
    income: Map<u32, i128>,
    tasks: Vec<ActiveTask>,
    inputs: Map<u32, i128>,
    outputs: Map<u32, i128>,
}

struct Counts<'a>(&'a Workforce);

impl Serialize for Counts<'_> {
    fn serialize<S: Serializer>(&self, out: S) -> Result<S::Ok, S::Error> {
        struct Row<'a>(&'a Map<u32, Pay>);
        impl Serialize for Row<'_> {
            fn serialize<S: Serializer>(&self, out: S) -> Result<S::Ok, S::Error> {
                out.collect_map(
                    self.0
                        .iter()
                        .filter(|(_, p)| p.count > 0)
                        .map(|(h, p)| (h, p.count)),
                )
            }
        }
        let mut map = out.serialize_map(None)?;
        for (e, rows) in &self.0.links {
            if rows.values().any(|p| p.count > 0) {
                map.serialize_entry(e, &Row(rows))?;
            }
        }
        map.end()
    }
}

struct Segments<'a>(&'a Workforce);
impl Serialize for Segments<'_> {
    fn serialize<S: Serializer>(&self, out: S) -> Result<S::Ok, S::Error> {
        out.collect_seq(self.0.links.values().flat_map(|rows| rows.values()))
    }
}
struct Tasks<'a>(&'a WorkInProgress);
impl Serialize for Tasks<'_> {
    fn serialize<S: Serializer>(&self, out: S) -> Result<S::Ok, S::Error> {
        out.collect_seq(self.0.tasks.values())
    }
}

impl Serialize for Business {
    fn serialize<S: Serializer>(&self, out: S) -> Result<S::Ok, S::Error> {
        let mut record = out.serialize_struct("Business", 11)?;
        record.serialize_field("definition", &self.definition)?;
        record.serialize_field("debts", &self.debts)?;
        record.serialize_field("next_debt", &self.next_debt)?;
        record.serialize_field("bankrupt", &self.bankrupt)?;
        record.serialize_field("closed", &self.closed)?;
        record.serialize_field("employment", &Counts(&self.labor))?;
        record.serialize_field("payroll", &Segments(&self.labor))?;
        record.serialize_field("income", &self.income)?;
        record.serialize_field("tasks", &Tasks(&self.work))?;
        record.serialize_field("inputs", &self.inputs)?;
        record.serialize_field("outputs", &self.outputs)?;
        record.end()
    }
}

impl TryFrom<Records> for Business {
    type Error = String;
    fn try_from(mut wire: Records) -> KernelResult<Self> {
        let mut b = Business::new(wire.definition);
        b.debts = wire.debts;
        b.next_debt = wire.next_debt;
        b.bankrupt = wire.bankrupt;
        b.closed = wire.closed;
        b.income = wire.income;
        b.inputs = wire.inputs;
        b.outputs = wire.outputs;
        let mut prior = None;
        for mut p in wire.payroll {
            let (e, h) = (p.enterprise, p.household);
            if prior.is_some_and(|k| k >= (e, h)) {
                return Err(invalid("业务状态无效：计薪记录重复或乱序"));
            }
            prior = Some((e, h));
            if let Some(n) = wire.employment.get_mut(&e).and_then(|m| m.remove(&h)) {
                if n <= 0 {
                    return Err(invalid("就业人数无效"));
                }
                p.count = n;
                b.labor.change(e, h, n)?;
            }
            // 旧版在发薪日解除雇佣可能残留一个零额游标。
            b.labor.links.entry(e).or_default().insert(h, p);
            b.labor.employers.entry(h).or_default().insert(e);
        }
        if wire.employment.values().any(|m| !m.is_empty()) {
            return Err(invalid("就业人数无效：缺少计薪记录"));
        }
        let mut versions = Set::new();
        for mut job in wire.tasks {
            if let Some(terms) = job.started.take() {
                let shared = versions.get(&terms).cloned().unwrap_or_else(|| {
                    versions.insert(terms.clone());
                    terms
                });
                job.started = Some(shared);
            } else {
                job.started = Some(b.start_terms(job.task.recipe)?);
            }
            b.work.insert(job, &mut b.labor)?;
        }
        b.work.started.clear();
        Ok(b)
    }
}

impl Business {
    pub(in crate::runtime) fn rebuild_indexes(&mut self, tick: u32) {
        for (&id, debt) in &self.debts {
            self.index.register(id, debt, tick);
        }
        self.changes
            .review
            .extend(self.bankrupt.difference(&self.closed).copied());
    }
}
