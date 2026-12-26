//! Read the published version held by a strategy. Only requested records cross
//! the adapter, including sparse inventory and derived production capacities.
use crate::{runtime::Global, Json, Res};
use serde_json::json;
use std::sync::Arc;

#[derive(Clone, Copy, PartialEq)]
enum Scope {
    World,
    Households,
    Enterprises,
    Recipes,
    Entities,
    Transit,
    Production,
    Debts,
    Inventory(u32),
    Capacity(u32),
}

pub struct Published(Arc<Global>, Scope);
impl PartialEq for Published {
    fn eq(&self, other: &Self) -> bool {
        self.1 == other.1 && Arc::ptr_eq(&self.0, &other.0)
    }
}
pub enum Field {
    Data(Json),
    Map(Published),
    Record(Json, &'static str, Published),
}

impl Published {
    pub(crate) fn new(data: Arc<Global>) -> Self {
        Self(data, Scope::World)
    }
    fn at(&self, scope: Scope) -> Self {
        Self(self.0.clone(), scope)
    }
    pub fn field(&self, name: &str) -> Res<Field> {
        use Scope::*;
        if !matches!(self.1, World) {
            return Err("全局信息映射需要整数 ID".into());
        }
        let scope = match name {
            "tick" => return Ok(Field::Data(json!(self.0.tick))),
            "households" => Households,
            "enterprises" => Enterprises,
            "recipes" => Recipes,
            "entities" => Entities,
            "transit" => Transit,
            "production" => Production,
            "debts" => Debts,
            _ => return Err(format!("全局信息没有字段 {name}")),
        };
        Ok(Field::Map(self.at(scope)))
    }
    pub fn length(&self) -> Res<usize> {
        use Scope::*;
        let g = &self.0;
        Ok(match self.1 {
            World => return Err("请选择全局信息映射".into()),
            Households => g.households.len(),
            Enterprises => g.enterprises.len(),
            Recipes | Capacity(_) => g.recipes.len(),
            Entities => g.entities.len(),
            Transit => g.transit.len(),
            Production => g.production.len(),
            Debts => g.debts.len(),
            Inventory(_) => g.goods.len(),
        })
    }
    pub fn ids(&self) -> Res<Vec<u64>> {
        use Scope::*;
        let g = &self.0;
        Ok(match self.1 {
            World => return Err("请选择全局信息映射".into()),
            Households => g.households.keys().copied().map(u64::from).collect(),
            Enterprises => g.enterprises.keys().copied().map(u64::from).collect(),
            Recipes | Capacity(_) => g.recipes.keys().copied().map(u64::from).collect(),
            Entities => g.entities.keys().copied().map(u64::from).collect(),
            Transit => g.transit.keys().copied().collect(),
            Production => g.production.keys().copied().map(u64::from).collect(),
            Debts => g.debts.keys().copied().collect(),
            Inventory(_) => g.goods.iter().copied().map(u64::from).collect(),
        })
    }
    pub fn row(&self, key: u64) -> Res<Field> {
        use Scope::*;
        let g = &self.0;
        let bad = || format!("全局信息 ID {key} 无效");
        let id = || u32::try_from(key).map_err(|_| bad());
        let row = match self.1 {
            World => return Err("请选择全局信息字段".into()),
            Households => json!(g.households.get(&id()?).ok_or_else(bad)?),
            Enterprises => {
                let e = id()?;
                let firm = g.enterprises.get(&e).ok_or_else(bad)?;
                return Ok(Field::Record(json!(firm), "capacity", self.at(Capacity(e))));
            }
            Recipes => json!(g.recipes.get(&id()?).ok_or_else(bad)?),
            Entities => {
                let e = id()?;
                let row = g.entities.get(&e).ok_or_else(bad)?;
                return Ok(Field::Record(
                    json!({"cash": row.cash}),
                    "inventory",
                    self.at(Inventory(e)),
                ));
            }
            Transit => json!(g.transit.get(&key).ok_or_else(bad)?),
            Production => json!(g.production.get(&id()?).ok_or_else(bad)?),
            Debts => json!(g.debts.get(&key).ok_or_else(bad)?),
            Inventory(e) => {
                let good = id()?;
                g.goods.binary_search(&good).map_err(|_| bad())?;
                json!(g.entities[&e].inventory.get(&good).copied().unwrap_or(0))
            }
            Capacity(e) => json!(g.capacity(e, id()?)?),
        };
        Ok(Field::Data(row))
    }
    pub fn total(&self, field: &str, good_id: Option<u32>) -> Res<i128> {
        if !matches!(self.1, Scope::World) {
            return Err("只能通过 kernel.gi.total 汇总".into());
        }
        self.0.total(field, good_id)
    }
}
