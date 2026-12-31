//! 只保存该主体在当前阶段可见的记录。Python 按字段首次读取时转换。
use super::{invalid, orders::project_order};
use crate::{
    runtime::{Debt, Decision, EnterpriseView, Pay, Pending, Proposal, Task},
    Order,
};
use pyo3::{exceptions::PyKeyError, prelude::*, types::PyDict};
use std::collections::BTreeMap as Map;

macro_rules! fields {
    ($py:expr, $v:ident, $($key:ident),+) => {{
        let d = PyDict::new($py);
        $(d.set_item(stringify!($key), &$v.$key)?;)+
        d
    }};
}
fn task<'p>(py: Python<'p>, v: &Task) -> PyResult<&'p PyDict> {
    Ok(fields!(py, v, enterprise, recipe, batches, workers, due))
}

#[pyclass(frozen)]
struct Private {
    labels: Vec<u32>,
    rows: Map<u32, [i64; 3]>,
    orders: Vec<(Order, Option<Pending>)>,
    enterprise: Option<(Vec<u32>, i64)>,
    income: Option<i128>,
    debts: Vec<(u64, Debt)>,
    employment: Vec<(u32, u32, i64)>,
    production: Vec<Task>,
    payroll: Vec<Pay>,
}

pub(super) fn subject(py: Python<'_>, input: Decision<'_>) -> PyResult<PyObject> {
    debug_assert!(input.fields.entity_id);
    let b = input.business;
    let data = Private {
        labels: input.labels.to_vec(),
        rows: input.rows,
        orders: input
            .orders
            .into_iter()
            .map(|v| (v.order.clone(), v.pending.cloned()))
            .collect(),
        enterprise: b.enterprise.cloned(),
        income: b.income,
        debts: b.debts.into_iter().map(|(id, d)| (id, *d)).collect(),
        employment: b.employment,
        production: b.production.into_iter().cloned().collect(),
        payroll: b.payroll.into_iter().cloned().collect(),
    };
    Ok((input.entity, Py::new(py, data)?).into_py(py))
}

#[pymethods]
impl Private {
    fn keys(&self) -> Vec<&'static str> {
        let mut fields = vec![
            "ledger",
            "orders",
            "labels",
            "debts",
            "employment",
            "production",
            "payroll",
        ];
        if self.enterprise.is_some() {
            fields.extend(["production_goods", "wage_per_tick"]);
        }
        if self.income.is_some() {
            fields.push("income");
        }
        fields
    }
    fn __getitem__(&self, py: Python<'_>, key: &str) -> PyResult<PyObject> {
        let missing = || PyKeyError::new_err(key.to_owned());
        match key {
            "labels" => Ok(self.labels.to_object(py)),
            "ledger" => {
                let ledger = PyDict::new(py);
                for (g, row) in &self.rows {
                    let item = PyDict::new(py);
                    for (key, value) in crate::STATE_NAMES.iter().zip(row) {
                        item.set_item(key, value)?;
                    }
                    ledger.set_item(g, item)?;
                }
                Ok(ledger.into())
            }
            "orders" => {
                let mut list = Vec::new();
                for (o, p) in &self.orders {
                    let row = project_order(py, o, true)?;
                    if let Some(p) = p {
                        row.set_item("pending", fields!(py, p, goods, net, tax))?;
                    }
                    list.push(row);
                }
                Ok(list.into_py(py))
            }
            "income" => Ok(self.income.ok_or_else(missing)?.into_py(py)),
            "production_goods" => Ok(self
                .enterprise
                .as_ref()
                .ok_or_else(missing)?
                .0
                .to_object(py)),
            "wage_per_tick" => Ok(self.enterprise.as_ref().ok_or_else(missing)?.1.into_py(py)),
            "debts" => {
                let debts = PyDict::new(py);
                for (id, d) in &self.debts {
                    debts.set_item(
                        *id,
                        fields!(py, d, creditor, debtor, due, outstanding, wage),
                    )?;
                }
                Ok(debts.into())
            }
            "employment" => Ok(self.employment.to_object(py)),
            "production" => Ok(self
                .production
                .iter()
                .map(|v| task(py, v))
                .collect::<PyResult<Vec<_>>>()?
                .into_py(py)),
            "payroll" => {
                let mut rows = Vec::new();
                for p in &self.payroll {
                    rows.push(fields!(py, p, enterprise, household, last, earned));
                }
                Ok(rows.into_py(py))
            }
            _ => Err(missing()),
        }
    }
}

pub(super) fn cases<'p>(
    py: Python<'p>,
    cases: Map<u32, EnterpriseView<'_>>,
) -> PyResult<&'p PyDict> {
    let out = PyDict::new(py);
    for (e, v) in cases {
        let d = fields!(py, v, bankrupt, cash, inventory);
        for (key, rows) in [("debts", v.debts), ("claims", v.claims)] {
            let map = PyDict::new(py);
            for (id, r) in rows {
                map.set_item(
                    id,
                    fields!(py, r, creditor_id, debtor_id, outstanding, due_tick, wage),
                )?;
            }
            d.set_item(key, map)?;
        }
        let orders = PyDict::new(py);
        for (id, r) in v.pending_orders {
            orders.set_item(
                id,
                fields!(py, r, seller_id, buyer_id, good_id, qty, due_tick, net),
            )?;
        }
        d.set_item("pending_orders", orders)?;
        d.set_item(
            "production",
            v.production
                .into_iter()
                .map(|v| task(py, v))
                .collect::<PyResult<Vec<_>>>()?,
        )?;
        d.set_item("employed", v.employed)?;
        d.set_item("accrued_wages", v.accrued_wages)?;
        out.set_item(e, d)?;
    }
    Ok(out)
}

pub(super) fn proposal<'p>(py: Python<'p>, f: &Proposal) -> PyResult<&'p PyDict> {
    let row = fields!(py, f, seller_id, buyer_id, good_id, qty, price);
    if let Some(v) = f.source {
        row.set_item("ask_order", v.ask_order)?;
        row.set_item("bid_order", v.bid_order)?;
    }
    if let Some(v) = f.duration {
        row.set_item("duration", v)?;
    }
    Ok(row)
}

pub(super) fn liquidation(d: &PyDict) -> PyResult<crate::runtime::Liquidation> {
    use super::integer;
    use crate::runtime::Liquidation::*;
    let bad = || invalid("declare_bankruptcy 返回值无效");
    let e = integer(d, "e")?;
    let kind: &str = d.get_item("kind")?.ok_or_else(bad)?.extract()?;
    Ok(match (kind, d.len()) {
        ("SettleInKind", 6) => SettleInKind {
            e,
            debt_id: integer(d, "debt_id")?,
            good_id: integer(d, "good_id")?,
            qty: integer(d, "qty")?,
            amount: integer(d, "amount")?,
        },
        ("Auction", 6) => Auction {
            e,
            buyer_id: integer(d, "buyer_id")?,
            good_id: integer(d, "good_id")?,
            qty: integer(d, "qty")?,
            price: integer(d, "price")?,
        },
        ("WriteOff", 4) => WriteOff {
            e,
            debt_id: integer(d, "debt_id")?,
            amount: integer(d, "amount")?,
        },
        ("TransferAsset", 5) => TransferAsset {
            e,
            recipient_id: integer(d, "recipient_id")?,
            good_id: integer(d, "good_id")?,
            qty: integer(d, "qty")?,
        },
        ("AssignClaim", 4) => AssignClaim {
            e,
            recipient_id: integer(d, "recipient_id")?,
            debt_id: integer(d, "debt_id")?,
        },
        _ => return Err(bad()),
    })
}
