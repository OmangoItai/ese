use crate::world::{Definition, Enterprise, EntityKind, Recipe};
use crate::{encode_world, World, SINK_ENTITY_ID, USER_GOOD_ID_START};
use pyo3::exceptions::{PyIOError, PyValueError};
use pyo3::prelude::*;
use std::collections::BTreeMap as Map;
use std::fs;
// ---------- PyO3：世界文件构造器 ----------
//
// 世界文件格式由内核定义（design 0.3）。上层不手写二进制：用 `WorldBuilder` 逐条登记，
// `write()` 时内核按世界文件格式编码。这样格式只有一处定义，Python 侧无需知道字节布局。

/// 世界文件构造器。只做「登记 + 编码」，不做任何经济语义。
#[pyclass(name = "WorldBuilder")]
pub struct WorldBuilder {
    pub(super) world: World,
}

#[pymethods]
impl WorldBuilder {
    #[new]
    fn new(n_entities: u32) -> Self {
        WorldBuilder {
            world: World::new(n_entities),
        }
    }

    /// 登记一个用户商品：good_id 为非零唯一 ID，labels 由用户代码给出（内核排序去重）。
    fn add_good(&mut self, good_id: u32, labels: Vec<u32>, delivery_duration: u32) -> PyResult<()> {
        self.world
            .catalogue_mut()
            .register_good(good_id, &labels, delivery_duration)
            .map_err(PyValueError::new_err)
    }

    /// 登记初始持有量（走 `seed_holding`，是一笔真记账，不是直接写格子）。
    /// 未登记的商品 / 负数 / 货币 id 一律报错。
    fn set_holding(&mut self, entity_id: u32, good_id: u32, qty: i64) -> PyResult<()> {
        if entity_id >= self.world.n_entities() {
            return Err(PyValueError::new_err(format!(
                "entity_id {} 越界（n_entities={}）",
                entity_id,
                self.world.n_entities()
            )));
        }
        if entity_id == SINK_ENTITY_ID {
            return Err(PyValueError::new_err(
                "entity 0 是 sink，不能作为持有方（用 set_sink_gone 记累计离开量）",
            ));
        }
        if good_id < USER_GOOD_ID_START {
            return Err(PyValueError::new_err(
                "货币不进库存，用 set_money 记 hold 态货币",
            ));
        }
        // 即使数量为零也必须先核对商品登记；内核验证后才跳过零值。
        self.world
            .seed_holding(entity_id, good_id, qty)
            .map_err(PyValueError::new_err)
    }

    /// 记货币持有量。货币 good_id = 0，只有 hold 态；也是走一笔从 sink 的搬运。
    fn set_money(&mut self, entity_id: u32, amount: i64) -> PyResult<()> {
        if entity_id >= self.world.n_entities() || entity_id == SINK_ENTITY_ID {
            return Err(PyValueError::new_err("entity_id 非法（0 是 sink）"));
        }
        if amount < 0 {
            return Err(PyValueError::new_err(format!(
                "初始货币必须 >= 0，收到 {}",
                amount
            )));
        }
        if amount == 0 {
            return Ok(());
        }
        self.world
            .seed_money(entity_id, amount)
            .map_err(PyValueError::new_err)
    }

    #[allow(clippy::too_many_arguments)]
    fn configure(
        &mut self,
        bank_id: u32,
        government_id: u32,
        mut labels: Map<u32, Vec<u32>>,
        household_count: u32,
        households: Map<u32, (i64, i64)>,
        mut enterprises: Map<u32, Enterprise>,
        recipes: Map<u32, Recipe>,
        precision: u32,
        rate_precision: u32,
        pay_period: u32,
        tax_ratio: (i64, i64),
        initial_mi: Map<u32, i64>,
        entity_kinds: Vec<String>,
    ) -> PyResult<()> {
        let kinds = entity_kinds
            .iter()
            .map(|kind| match kind.as_str() {
                "Sink" => Ok(EntityKind::Sink),
                "Bank" => Ok(EntityKind::Bank),
                "Government" => Ok(EntityKind::Government),
                "Household" => Ok(EntityKind::Household),
                "Enterprise" => Ok(EntityKind::Enterprise),
                _ => Err(PyValueError::new_err(format!("未知主体类别 {kind}"))),
            })
            .collect::<PyResult<_>>()?;
        for ids in labels.values_mut() {
            ids.sort_unstable();
            ids.dedup();
        }
        for (products, _) in enterprises.values_mut() {
            products.sort_unstable();
        }
        let def = Definition {
            entity_kinds: kinds,
            bank_id,
            government_id,
            labels,
            household_count,
            households,
            enterprises,
            recipes,
            precision,
            rate_precision,
            pay_period,
            tax_ratio,
            initial_mi,
        };
        self.world.configure(def).map_err(super::invalid)
    }

    #[staticmethod]
    #[pyo3(signature=(path, *, confirm_large=false))]
    fn load(path: &str, confirm_large: bool) -> PyResult<Self> {
        Ok(Self {
            world: load_initial(path, confirm_large)?,
        })
    }

    fn labels(&self) -> PyResult<Map<u32, Vec<u32>>> {
        Ok(self
            .world
            .definition()
            .map_err(super::invalid)?
            .labels
            .clone())
    }

    /// 编码并写出世界文件，返回文件指纹。
    fn write(&self, path: &str) -> PyResult<String> {
        let bytes = encode_world(&self.world).map_err(super::invalid)?;
        fs::write(path, &bytes).map_err(|e| PyIOError::new_err(e.to_string()))?;
        Ok(world_fingerprint(&bytes))
    }

    fn n_entities(&self) -> u32 {
        self.world.n_entities()
    }
    fn n_goods(&self) -> u32 {
        self.world.catalogue.n_goods()
    }
}

/// 只用于给世界文件打指纹；不参与模拟，不影响确定性。
pub(crate) fn world_fingerprint(bytes: &[u8]) -> String {
    // 仓内不引 sha2 依赖：这份指纹只给人看，够用即可（FNV-1a 64 字节十六进制）。
    let mut h: u64 = 0xcbf29ce484222325;
    for &b in bytes {
        h ^= b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    format!("fnv1a64:{:016x}", h)
}

pub(super) fn load_initial(path: &str, confirm_large: bool) -> PyResult<World> {
    crate::world::load_world_checked(path.as_ref(), |info| {
        crate::loader::check_direct_load(info, confirm_large)
    })
    .map_err(|message| {
        if let Some(error) = message.strip_prefix("IO: ") {
            PyIOError::new_err(error.to_owned())
        } else {
            PyValueError::new_err(message)
        }
    })
}
