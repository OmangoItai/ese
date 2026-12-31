//! Python 只获得本次回调的计划句柄。队列归属和可见位置由内核确定。
use super::{channels::Binding, declarations::decl_listing, integer, invalid, record};
use crate::runtime::{Edit, Instruction, Plan, Proposal, Queue};
use pyo3::{exceptions::PyRuntimeError, prelude::*, types::PyDict};
use std::sync::{Arc, Weak};

fn queue(name: &str) -> PyResult<Queue> {
    Ok(match name {
        "loans" => Queue::Loans,
        "employment" => Queue::Employment,
        "goods" => Queue::Goods,
        "layoffs" => Queue::Layoffs,
        "production" => Queue::Production,
        "loan_orders" => Queue::LoanOrders,
        "labor_orders" => Queue::LaborOrders,
        "goods_orders" => Queue::GoodsOrders,
        "cancels" => Queue::Cancels,
        _ => return Err(invalid("未知计划队列")),
    })
}

fn parse_fill(d: &PyDict) -> PyResult<Proposal> {
    let bad = || invalid("拟成交字段或取值非法");
    let mut f = Proposal::direct(
        integer(d, "seller_id")?,
        integer(d, "buyer_id")?,
        integer(d, "good_id")?,
        integer(d, "qty")?,
        integer(d, "price")?,
    );
    if f.good_id == 0 {
        f.duration = Some(integer(d, "duration")?);
    }
    if d.len() != 5 + usize::from(f.duration.is_some()) {
        return Err(bad());
    }
    Ok(f)
}

fn instruction(kind: Queue, tick: u32, d: &PyDict) -> PyResult<Instruction> {
    Ok(match kind {
        Queue::Production if d.len() == 3 => Instruction::Production {
            entity_id: integer(d, "entity_id")?,
            recipe: integer(d, "recipe")?,
            batches: integer(d, "batches")?,
        },
        Queue::Layoffs if d.len() == 2 => Instruction::Layoff {
            entity_id: integer(d, "entity_id")?,
            count: integer(d, "count")?,
        },
        Queue::Cancels if d.len() == 2 => Instruction::Cancel {
            entity_id: integer(d, "entity_id")?,
            order_id: integer(d, "order_id")?,
        },
        Queue::Goods | Queue::Employment | Queue::Loans => Instruction::Fill(parse_fill(d)?),
        Queue::LoanOrders | Queue::LaborOrders | Queue::GoodsOrders => {
            Instruction::Order(decl_listing(d, 0, tick)?)
        }
        _ => return Err(invalid("计划指令字段无效")),
    })
}

#[pyclass]
pub(super) struct PlanHandle {
    plan: Option<Plan>,
    owner: Weak<()>,
}

impl PlanHandle {
    pub(super) fn new(plan: Plan, owner: &Arc<()>) -> Self {
        Self {
            plan: Some(plan),
            owner: Arc::downgrade(owner),
        }
    }

    pub(super) fn finish(&mut self) -> (Vec<Edit>, bool) {
        self.plan.take().unwrap().finish()
    }

    pub(super) fn clear_orders(&mut self) -> PyResult<()> {
        self.current()?;
        self.plan
            .as_mut()
            .unwrap()
            .clear_orders()
            .map_err(pyo3::exceptions::PyPermissionError::new_err)
    }

    fn current(&self) -> PyResult<&Plan> {
        let plan = self
            .plan
            .as_ref()
            .ok_or_else(|| PyRuntimeError::new_err("主体计划已失效"))?;
        Binding::check_plan(&self.owner)?;
        Ok(plan)
    }
}

#[pymethods]
impl PlanHandle {
    fn check_write(&self, name: &str) -> PyResult<()> {
        self.current()?
            .check_write(queue(name)?)
            .map_err(pyo3::exceptions::PyPermissionError::new_err)
    }

    fn check(&self, name: &str, tick: u32) -> PyResult<()> {
        self.current()?.check(queue(name)?, tick).map_err(invalid)
    }

    fn check_entity(&self, entity: u32) -> PyResult<()> {
        if !self.current()?.includes(entity) {
            return Err(invalid("主体不在决策作用域内"));
        }
        Ok(())
    }

    fn ticks(&self, name: &str) -> PyResult<Vec<u32>> {
        self.current()?.ticks(queue(name)?).map_err(invalid)
    }

    fn rows(&self, py: Python<'_>, name: &str, tick: u32) -> PyResult<PyObject> {
        let rows = self.current()?.rows(queue(name)?, tick).map_err(invalid)?;
        Ok(record(py, &rows)?.into())
    }

    #[pyo3(signature = (name, tick, position, value))]
    fn edit(
        &mut self,
        name: &str,
        tick: u32,
        position: Option<usize>,
        value: Option<&PyDict>,
    ) -> PyResult<()> {
        self.check_write(name)?;
        let kind = queue(name)?;
        let value = value.map(|d| instruction(kind, tick, d)).transpose()?;
        self.plan
            .as_mut()
            .unwrap()
            .record(Edit {
                tick,
                kind,
                position,
                value,
            })
            .map_err(invalid)
    }
}
