use crate::{GoodsCatalogue, Ledger, MONEY_GOOD_ID, SINK_ENTITY_ID};
/// 世界文件版本。与内核同版本读写；旧 `ESEWRLD1` / 旧 `.bin` 一律不兼容，报错。
pub const WORLD_VERSION: u32 = 8;
const WORLD_MAGIC: &[u8; 8] = b"ESEWRLD2";
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap as Map;

pub(crate) type Basket = Map<u32, i64>;
pub(crate) type Enterprise = (Vec<u32>, i64);
// 每倍投入、每倍产出、每倍人数、生产耗时。
pub(crate) type Recipe = (Basket, Basket, i64, u32);

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Definition {
    pub bank_id: u32,
    pub government_id: u32,
    pub labels: Map<u32, Vec<u32>>,
    pub household_count: u32,
    pub households: Map<u32, (i64, i64)>,
    pub enterprises: Map<u32, Enterprise>,
    pub recipes: Map<u32, Recipe>,
    pub precision: u32,
    pub rate_precision: u32,
    pub pay_period: u32,
    pub initial_mi: Basket,
    pub tax_ratio: (i64, i64),
}

impl Definition {
    pub fn validate(&self, n: u32, cat: &GoodsCatalogue) -> Result<(), String> {
        let valid = |e| (1..n).contains(&e);
        if !valid(self.bank_id) || !valid(self.government_id) || self.bank_id == self.government_id
        {
            return Err("银行与政府 ID 无效".into());
        }
        if self.labels.keys().any(|&e| !valid(e)) {
            return Err("主体标签引用无效".into());
        }
        if self.pay_period == 0
            || 10_i128.checked_pow(self.rate_precision).is_none()
            || 10_i128.checked_pow(self.precision).is_none()
            || self.tax_ratio.1 <= 0
            || !(0..=self.tax_ratio.1).contains(&self.tax_ratio.0)
        {
            return Err("发薪周期、定点精度或初始税率无效".into());
        }
        if self
            .initial_mi
            .iter()
            .any(|(&g, &price)| !cat.is_registered(g) || price < 0)
        {
            return Err("初始行情 initial_mi 商品引用或价格无效".into());
        }
        for (inputs, outputs, workers, _) in self.recipes.values() {
            if *workers < 0 {
                return Err("配方每倍所需人数不能为负".into());
            }
            if outputs.is_empty()
                || inputs
                    .iter()
                    .chain(outputs)
                    .any(|(&g, &q)| !cat.is_registered(g) || q <= 0)
            {
                return Err("配方商品引用或数量无效".into());
            }
        }
        for (&e, (goods, wage)) in &self.enterprises {
            if !valid(e)
                || e == self.bank_id
                || e == self.government_id
                || *wage < 0
                || goods
                    .iter()
                    .any(|g| !self.recipes.values().any(|r| r.1.contains_key(g)))
            {
                return Err(format!("企业 {e} 的 ID、工资或生产范围无效"));
            }
        }
        if self.household_count as usize != self.households.len() {
            return Err("户数与家庭 ID 数不一致".into());
        }
        for (&h, &(capacity, money)) in &self.households {
            if !valid(h)
                || h == self.bank_id
                || h == self.government_id
                || self.enterprises.contains_key(&h)
                || money < 0
                || capacity < 0
            {
                return Err(format!("家庭 {h} 的 ID、人口或存款无效"));
            }
        }
        Ok(())
    }
}

//
// 库存不再是独立表：库存(e) 就是账本 (e, ·, hold) 的视图（design 1.2）。
#[derive(Clone, Debug)]
pub struct World {
    pub catalogue: GoodsCatalogue,
    pub ledger: Ledger,
    n_entities: u32,
    definition: Option<Definition>,
}

impl World {
    pub fn new(n_entities: u32) -> Self {
        World {
            catalogue: GoodsCatalogue::new(),
            ledger: Ledger::new(n_entities, SINK_ENTITY_ID),
            n_entities,
            definition: None,
        }
    }
    pub fn configure(&mut self, definition: Definition) -> Result<(), String> {
        definition.validate(self.n_entities, &self.catalogue)?;
        if self.definition.is_some() {
            return Err("世界已配置".into());
        }
        for &h in definition.households.keys() {
            if self.ledger.states_of(h, MONEY_GOOD_ID)[0] != 0 {
                return Err(format!("家庭 {h} 重复登记存款"));
            }
        }
        for (&h, &(_, money)) in &definition.households {
            self.seed_money(h, money)?;
        }
        self.definition = Some(definition);
        Ok(())
    }

    pub fn definition(&self) -> Result<&Definition, String> {
        let def = self.definition.as_ref().ok_or("初始世界缺少定义")?;
        for (&h, &(_, money)) in &def.households {
            if self.ledger.states_of(h, MONEY_GOOD_ID)[0] != money {
                return Err(format!("家庭 {h} 初始存款与账本不符"));
            }
        }
        Ok(def)
    }

    pub fn n_entities(&self) -> u32 {
        self.n_entities
    }
    pub fn ledger(&self) -> &Ledger {
        &self.ledger
    }
    pub fn ledger_mut(&mut self) -> &mut Ledger {
        &mut self.ledger
    }
    pub fn catalogue_mut(&mut self) -> &mut GoodsCatalogue {
        &mut self.catalogue
    }

    /// 给初始状态注入持有量。
    ///
    /// 这不是一笔「搬运」，而是**初值设定**：世界里的初始存量没有「谁生产了它」，
    /// 它不在任何人的账上产生，也不是从系统里出去的。所以它不该走 sink.gone。
    ///
    /// 语义是**离开**、累计只增。若拿它当「进来的源头」，同一格就同时表示「出去」和
    /// 「进来」，gone 会出现负数——那正好是 A4 想禁止的「东西从系统外回来」。
    /// 因此初值直接落到 hold 格，并记在 `initial_stock` 里，作为 A2 的基线常数。
    /// （A2 的口径是「恒定」，不是「等于某个绝对值」，基线从哪来不影响判定。）
    pub fn seed_holding(&mut self, entity_id: u32, good_id: u32, qty: i64) -> Result<(), String> {
        if !self.catalogue.is_registered(good_id) {
            return Err(format!("good_id {} 未在目录登记", good_id));
        }
        if entity_id == SINK_ENTITY_ID {
            return Err("sink 不能作为持有方".into());
        }
        if qty < 0 {
            return Err(format!("初始持有量必须 >= 0，收到 {}", qty));
        }
        if qty == 0 {
            return Ok(());
        }
        self.ledger.seed_add(entity_id, good_id, qty)
    }

    /// 货币版本，同上。
    pub fn seed_money(&mut self, entity_id: u32, amount: i64) -> Result<(), String> {
        if entity_id == SINK_ENTITY_ID {
            return Err("sink 不能作为持有方".into());
        }
        if self
            .definition
            .as_ref()
            .is_some_and(|d| d.households.contains_key(&entity_id))
        {
            return Err("家庭存款已登记".into());
        }
        if amount < 0 {
            return Err(format!("初始货币必须 >= 0，收到 {}", amount));
        }
        if amount == 0 {
            return Ok(());
        }
        self.ledger.seed_add(entity_id, MONEY_GOOD_ID, amount)
    }
}

// ---------- 世界文件读写 ----------
//
// 布局（全部小端）：
//   magic "ESEWRLD2"(8) | version u32 | n_entities u32 | n_goods u32 |
//   [n_goods 段] good_id u32, delivery_duration u32, n_labels u32, labels u32 * n_labels |
//   [账本段] n_rows u32, 每行: entity_id u32, n_items u32, (good_id u32, 三态 i64 * 3) * n_items
//
//   [定义段] 其余字节为 Definition 的 UTF-8 JSON。
// 加载即重建两向索引，与逐条 register_good 等价。

fn put_u32(out: &mut Vec<u8>, v: u32) {
    out.extend_from_slice(&v.to_le_bytes());
}
fn put_i64(out: &mut Vec<u8>, v: i64) {
    out.extend_from_slice(&v.to_le_bytes());
}

struct Cursor<'a> {
    b: &'a [u8],
    p: usize,
}
impl<'a> Cursor<'a> {
    fn new(b: &'a [u8]) -> Self {
        Cursor { b, p: 0 }
    }
    fn u32(&mut self) -> Result<u32, String> {
        if self.p + 4 > self.b.len() {
            return Err("world file truncated (u32)".into());
        }
        let v = u32::from_le_bytes(self.b[self.p..self.p + 4].try_into().unwrap());
        self.p += 4;
        Ok(v)
    }
    fn i64(&mut self) -> Result<i64, String> {
        if self.p + 8 > self.b.len() {
            return Err("world file truncated (i64)".into());
        }
        let v = i64::from_le_bytes(self.b[self.p..self.p + 8].try_into().unwrap());
        self.p += 8;
        Ok(v)
    }
}

pub fn encode_world(w: &World) -> Result<Vec<u8>, String> {
    let definition = w.definition()?;
    definition.validate(w.n_entities, &w.catalogue)?;
    if w.ledger.n_entities() != w.n_entities {
        return Err("世界主体数与账本不一致".into());
    }
    let mut out = Vec::new();
    out.extend_from_slice(WORLD_MAGIC);
    put_u32(&mut out, WORLD_VERSION);
    put_u32(&mut out, w.n_entities);
    put_u32(&mut out, w.catalogue.n_goods());

    for g in w.catalogue.good_ids() {
        let labels = w.catalogue.labels_of(g);
        put_u32(&mut out, g);
        put_u32(
            &mut out,
            w.catalogue.delivery_duration(g).expect("目录中的商品"),
        );
        put_u32(&mut out, labels.len() as u32);
        for &lab in labels {
            put_u32(&mut out, lab);
        }
    }

    // 账本：只写非空行，行按 entity_id 升序，行内按 good_id 升序。

    let rows: Vec<_> = (0..w.n_entities)
        .filter_map(|e| {
            let items = w.ledger.entries(e);
            if items.is_empty() {
                None
            } else {
                Some((e, items))
            }
        })
        .collect();
    put_u32(&mut out, rows.len() as u32);
    for (e, items) in rows {
        put_u32(&mut out, e);
        put_u32(&mut out, items.len() as u32);
        for (g, bal) in items {
            put_u32(&mut out, g);
            for v in bal {
                put_i64(&mut out, v);
            }
        }
    }
    serde_json::to_writer(&mut out, definition).map_err(|e| e.to_string())?;
    Ok(out)
}

pub fn decode_world(bytes: &[u8]) -> Result<World, String> {
    if bytes.len() < 8 {
        return Err("world file too short".into());
    }
    if &bytes[0..8] != WORLD_MAGIC {
        // 旧 ESEWRLD1 或未知格式，一律拒绝，不做静默转换。
        return Err(format!(
            "bad world magic (期望 {:?}，旧 ESEWRLD1 不兼容)",
            std::str::from_utf8(WORLD_MAGIC).unwrap()
        ));
    }
    let mut c = Cursor::new(&bytes[8..]);
    let version = c.u32()?;
    if version != WORLD_VERSION {
        return Err(format!(
            "world version {} != kernel {}（不做静默转换）",
            version, WORLD_VERSION
        ));
    }
    let n_entities = c.u32()?;
    let n_goods = c.u32()?;
    let mut w = World::new(n_entities);
    for _ in 0..n_goods {
        let g = c.u32()?;
        let delivery_duration = c.u32()?;
        let n_labels = c.u32()?;
        let mut labels = Vec::new();
        for _ in 0..n_labels {
            labels.push(c.u32()?);
        }
        w.catalogue
            .register_good(g, &labels, delivery_duration)
            .map_err(|e| format!("world goods 段非法: {}", e))?;
    }
    let n_rows = c.u32()?;
    let mut prev_e: Option<u32> = None;
    for _ in 0..n_rows {
        let e = c.u32()?;
        if e >= n_entities {
            return Err(format!(
                "world 账本 entity_id {} 越界（n_entities={}）",
                e, n_entities
            ));
        }
        if let Some(p) = prev_e {
            if e <= p {
                return Err("world 账本行未按 entity_id 升序".into());
            }
        }
        prev_e = Some(e);
        let n_items = c.u32()?;
        let mut prev_g: Option<u32> = None;
        for _ in 0..n_items {
            let g = c.u32()?;
            let mut bal = [0i64; 3];
            for v in bal.iter_mut() {
                *v = c.i64()?;
            }
            if !w.catalogue.is_registered(g) && g != MONEY_GOOD_ID {
                return Err(format!("world 账本引用了未登记商品 {}", g));
            }
            if let Some(p) = prev_g {
                if g <= p {
                    return Err("world 账本条目未按 good_id 升序".into());
                }
            }
            prev_g = Some(g);
            if bal.iter().all(|&b| b == 0) {
                return Err(format!("world 账本条目三态全零（entity {} good {}）", e, g));
            }
            w.ledger
                .set_balance(e, g, bal)
                .map_err(|err| format!("world 账本非法: {}", err))?;
        }
    }
    let definition: Definition =
        serde_json::from_slice(&c.b[c.p..]).map_err(|e| format!("世界定义无效 {e}"))?;
    definition.validate(w.n_entities, &w.catalogue)?;
    // 文件账本已经包含整户存款。
    w.definition = Some(definition);
    w.definition()?;
    Ok(w)
}
