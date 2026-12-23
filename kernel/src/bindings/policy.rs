use super::{invalid, orders::project_order, parse_decide, parse_gov_decl, record};
use crate::runtime::{BusinessView, Decision, EnterpriseView, Policy, Proposal};
use crate::Declarations;
use pyo3::{
    prelude::*,
    types::{PyDict, PyList},
};
use std::collections::BTreeMap as Map;

pub(super) struct PythonPolicy<'py>(pub &'py PyAny);
pub(super) struct CallbackError(pub PyErr);
impl From<String> for CallbackError {
    fn from(message: String) -> Self {
        Self(invalid(message))
    }
}
impl From<PyErr> for CallbackError {
    fn from(error: PyErr) -> Self {
        Self(error)
    }
}

fn own<'py>(py: Python<'py>, view: BusinessView<'_>) -> PyResult<&'py PyDict> {
    let d = PyDict::new(py);
    if let Some((goods, wage)) = view.enterprise {
        d.set_item("production_goods", goods)?;
        d.set_item("wage_per_tick", wage)?;
    }
    if let Some(income) = view.income {
        d.set_item("income", income)?;
    }
    d.set_item("debts", record(py, &view.debts)?)?;
    d.set_item("employment", view.employment)?;
    d.set_item("production", record(py, &view.production)?)?;
    d.set_item("payroll", record(py, &view.payroll)?)?;
    Ok(d)
}

fn subject(py: Python<'_>, input: Decision<'_>) -> PyResult<PyObject> {
    let mut orders = Vec::new();
    for view in input.orders {
        let item = project_order(py, view.order, true)?;
        if let Some(p) = view.pending {
            item.set_item("pending", record(py, p)?)?;
        }
        orders.push(item);
    }
    Ok((input.entity, input.rows, orders, own(py, input.business)?).into_py(py))
}

impl Policy for PythonPolicy<'_> {
    type Error = CallbackError;

    fn custom(&self) -> Result<bool, Self::Error> {
        Ok(self.0.getattr("custom")?.extract()?)
    }
    fn decide(&self, input: Decision<'_>) -> Result<Declarations, Self::Error> {
        let tick = input.tick;
        let custom = input.custom;
        let ret = self.0.call_method1(
            "decide",
            (
                tick,
                input.mi.clone(),
                input.gov.clone(),
                input.tax,
                subject(self.0.py(), input)?,
            ),
        )?;
        Ok(parse_decide(ret, tick, custom)?)
    }
    fn regulate(
        &self,
        tick: u32,
        mi: &Map<u32, i64>,
        gov: &Map<String, i64>,
        tax: (i64, i64),
        bank: u32,
        government: u32,
    ) -> Result<Declarations, Self::Error> {
        let ret = self
            .0
            .call_method1("regulate", (tick, mi.clone(), gov.clone(), tax))?;
        Ok(parse_gov_decl(ret, tick, bank, government)?)
    }
    fn order_due(&self, ids: &[u64]) -> Result<Vec<u64>, Self::Error> {
        Ok(self
            .0
            .call_method1("order_due", (ids.to_vec(),))?
            .extract()?)
    }
    fn order_debts(
        &self,
        debts: Map<u64, (i64, i64)>,
    ) -> Result<Option<Vec<(u64, i64)>>, Self::Error> {
        Ok(self.0.call_method1("order_debts", (debts,))?.extract()?)
    }
    fn declare_bankruptcy(
        &self,
        states: Map<u32, EnterpriseView<'_>>,
    ) -> Result<Vec<u32>, Self::Error> {
        let py = self.0.py();
        let dict = PyDict::new(py);
        for (e, state) in states {
            let d = own(py, state.business)?;
            d.set_item("cash", state.cash)?;
            d.set_item("inventory", state.inventory)?;
            dict.set_item(e, d)?;
        }
        Ok(self
            .0
            .call_method1("declare_bankruptcy", (dict,))?
            .extract()?)
    }
    fn rank_orders(&self, goods: Map<u64, u32>) -> Result<Option<[Vec<u64>; 3]>, Self::Error> {
        let ranked: Option<(Vec<u64>, Vec<u64>, Vec<u64>)> =
            self.0.call_method1("rank_orders", (goods,))?.extract()?;
        Ok(ranked.map(|(cash, labour, goods)| [cash, labour, goods]))
    }
    fn lending(&self, buyer: &crate::Order, seller: &crate::Order) -> Result<(i64, i64), String> {
        let view = |o| project_order(self.0.py(), o, true).map_err(|e| e.to_string());
        self.0
            .call_method1("lending", (view(buyer)?, view(seller)?))
            .and_then(|r| r.extract())
            .map_err(|e| e.to_string())
    }
    fn pricing(&self, buyer: Decision<'_>, seller: Decision<'_>) -> Result<(i64, i64), String> {
        let py = self.0.py();
        let args = (
            subject(py, buyer).map_err(|e| e.to_string())?,
            subject(py, seller).map_err(|e| e.to_string())?,
        );
        self.0
            .call_method1("pricing", args)
            .and_then(|r| r.extract())
            .map_err(|e| e.to_string())
    }
    fn allocate(
        &self,
        mi: &Map<u32, i64>,
        validate: impl Fn(usize, &mut Proposal) -> Result<(), String>,
    ) -> Result<Vec<Proposal>, Self::Error> {
        let result = self.0.call_method1("allocate", (mi.clone(),))?;
        let rows = result
            .downcast::<PyList>()
            .map_err(|_| invalid("allocate 必须返回 list[Fill]"))?;

        rows.iter()
            .enumerate()
            .map(|(i, row)| {
                let bad = || invalid(format!("allocate[{i}] 拟成交字段或取值非法"));
                let d = row.downcast::<PyDict>().map_err(|_| bad())?;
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

                let mut proposal = Proposal::custom(seller_id, buyer_id, good_id, qty, price);
                if d.len() != if good_id == 0 { 6 } else { 5 } {
                    return Err(bad());
                }
                if good_id == 0 {
                    proposal.duration = Some(id("duration")?);
                }
                validate(i, &mut proposal).map_err(invalid)?;
                Ok(proposal)
            })
            .collect::<PyResult<Vec<_>>>()
            .map_err(Into::into)
    }
    fn admit(&self, proposal: &Proposal) -> Result<bool, Self::Error> {
        Ok(self
            .0
            .call_method1("admit", (record(self.0.py(), proposal)?,))?
            .extract()?)
    }
}
