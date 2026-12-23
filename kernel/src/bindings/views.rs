use crate::{decode_world, Cell, Ledger, World, SINK_ENTITY_ID, STATE_NAMES};
use pyo3::exceptions::{PyIOError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use std::fs;
// ---------- PyO3：GoodView 查询面（design 1.2 / SPEC 4） ----------

/// 商品目录的只读查询视图。持有 `World` 的拷贝，避免生命周期与 Python 侧可变性混在一起；
/// 查询是纯读、不消耗 PRNG、不影响重放。
/// 方法名按 design 1.2 / SPEC 4 原样给出（getLabelById / getIdByLabel），
/// 因此允许 non_snake_case —— 名字是文档定的，不是 Rust 惯例定的。
#[allow(non_snake_case)]
#[pyclass(name = "GoodView")]
pub struct GoodView {
    world: World,
}

#[pymethods]
#[allow(non_snake_case)]
impl GoodView {
    /// 从世界文件加载只读目录视图（本步只用到 goods 段，库存段一并校验）。
    #[staticmethod]
    fn from_world_file(path: &str) -> PyResult<Self> {
        let bytes = fs::read(path).map_err(|e| PyIOError::new_err(e.to_string()))?;
        let world = decode_world(&bytes).map_err(PyValueError::new_err)?;
        Ok(GoodView { world })
    }

    /// 商品 -> 标签 id 数组。升序、去重；查不到返回空数组。
    fn getLabelById<'py>(&self, py: Python<'py>, good_id: u32) -> &'py PyList {
        PyList::new(py, self.world.catalogue.labels_of(good_id))
    }

    /// 标签 -> 商品 id 数组。升序、去重；查不到返回空数组。
    fn getIdByLabel<'py>(&self, py: Python<'py>, label_id: u32) -> &'py PyList {
        PyList::new(py, self.world.catalogue.goods_with_label(label_id))
    }

    /// 商品是否在目录里（供上层构造订单前检查）。
    fn is_registered(&self, good_id: u32) -> bool {
        self.world.catalogue.is_registered(good_id)
    }

    /// 目录里的用户商品总数（不含货币）。
    fn n_goods(&self) -> u32 {
        self.world.catalogue.n_goods()
    }

    /// 库存视图：entity 持有 {good_id: qty}，返回按 good_id 升序插入的 dict。
    /// 这是账本 hold 态的视图（design 1.2），不存第二份数据。
    fn inventory_of<'py>(&self, py: Python<'py>, entity_id: u32) -> PyResult<&'py PyDict> {
        let d = PyDict::new(py);
        for (g, q) in self.world.ledger.holdings(entity_id) {
            d.set_item(g, q)?;
        }
        Ok(d)
    }
}

// ---------- PyO3：账本操作面（design 1.5 / 1.6） ----------
//
// 第 2 步没有 tick 主循环，所以给 Python 一个能直接驱动账本的窗口：
// 用 `LedgerView` 建账、灌初始量、按模板搬运、读三态。
// 它不是用户可见面（SPEC §6「账本表结构」不可见），只是施工期的验证接口；
// 等第 3 步 tick 主循环接上后，Python 只通过策略与 ctx 间接影响账本，这个类会退成调试工具。
#[pyclass(name = "LedgerView")]
pub struct LedgerView {
    ledger: Ledger,
    n_entities: u32,
}

#[pymethods]
impl LedgerView {
    #[new]
    #[pyo3(signature = (n_entities, sink_id=SINK_ENTITY_ID))]
    fn new(n_entities: u32, sink_id: u32) -> PyResult<Self> {
        if n_entities == 0 {
            return Err(PyValueError::new_err("n_entities 必须 >= 1"));
        }
        if sink_id != SINK_ENTITY_ID || sink_id >= n_entities {
            return Err(PyValueError::new_err("sink_id 越界"));
        }
        Ok(LedgerView {
            ledger: Ledger::new(n_entities, sink_id),
            n_entities,
        })
    }

    fn n_entities(&self) -> u32 {
        self.n_entities
    }
    fn move_count(&self) -> u64 {
        self.ledger.move_count()
    }

    /// 给实体注入持有量（世界初值，不是一笔搬运；见 `Ledger::seed_add`）。
    fn seed(&mut self, entity_id: u32, good_id: u32, qty: i64) -> PyResult<()> {
        if entity_id == SINK_ENTITY_ID {
            return Err(PyValueError::new_err("sink 不能作为持有方"));
        }
        self.ledger
            .seed_add(entity_id, good_id, qty)
            .map_err(PyValueError::new_err)
    }

    /// T2 成交：hold -> 在途（不属于任何实体）。
    fn t2_fill(&mut self, entity_id: u32, good_id: u32, qty: i64) -> PyResult<()> {
        self.ledger
            .apply(Ledger::t2_fill(entity_id, good_id, qty))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    fn balance(&self, entity_id: u32, good_id: u32, state: &str) -> PyResult<i64> {
        let idx = state_index(state)?;
        Ok(self.ledger.balance(Cell::new(entity_id, good_id, idx)))
    }

    /// 某实体在某物上的三态，返回 dict {state_name: value}。
    fn states_of<'py>(
        &self,
        py: Python<'py>,
        entity_id: u32,
        good_id: u32,
    ) -> PyResult<&'py PyDict> {
        let d = PyDict::new(py);
        for (i, name) in STATE_NAMES.iter().enumerate() {
            d.set_item(*name, self.ledger.states_of(entity_id, good_id)[i])?;
        }
        Ok(d)
    }

    /// 库存视图（只有 hold 态的用户商品）。
    fn holdings<'py>(&self, py: Python<'py>, entity_id: u32) -> PyResult<&'py PyDict> {
        let d = PyDict::new(py);
        for (g, q) in self.ledger.holdings(entity_id) {
            d.set_item(g, q)?;
        }
        Ok(d)
    }

    /// 全局在途总量（按物）。
    fn total_in_transit(&self, good_id: u32) -> i64 {
        self.ledger.total_in_transit(good_id)
    }

    fn total_in_circulation(&self, good_id: u32) -> i128 {
        self.ledger.total_in_circulation(good_id)
    }

    fn settled_count(&self, entity_id: u32) -> u64 {
        self.ledger.settled_count(entity_id)
    }

    fn bump_settled(&mut self, entity_id: u32) -> PyResult<()> {
        self.ledger.bump_settled(entity_id).map_err(super::invalid)
    }
}

pub(super) fn state_index(name: &str) -> PyResult<u8> {
    STATE_NAMES
        .iter()
        .position(|&n| n == name)
        .map(|i| i as u8)
        .ok_or_else(|| {
            PyValueError::new_err(format!("未知状态 {:?}，只允许 {:?}", name, STATE_NAMES))
        })
}
