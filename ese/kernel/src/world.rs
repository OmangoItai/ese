use crate::{GoodsCatalogue, Ledger, MONEY_GOOD_ID, SINK_ENTITY_ID};
/// 世界文件版本。与内核同版本读写；旧 `ESEWRLD1` / 旧 `.bin` 一律不兼容，报错。
pub const WORLD_VERSION: u32 = 9;
const WORLD_MAGIC: &[u8; 8] = b"ESEWRLD2";
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap as Map, BTreeSet};
use std::fs::File;
use std::io::{BufReader, Cursor, Read, Seek, Write};
use std::path::Path;

pub(crate) type Basket = Map<u32, i64>;
pub(crate) type Enterprise = (Vec<u32>, i64);
// 每倍投入、每倍产出、每倍人数、生产耗时。
pub(crate) type Recipe = (Basket, Basket, i64, u32);

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum EntityKind {
    Sink,
    Bank,
    Government,
    Household,
    Enterprise,
}

// BTreeMap 的默认反序列化会让重复 ID 的后一项覆盖前一项。
fn unique_records<'de, D, V>(deserializer: D) -> Result<Map<u32, V>, D::Error>
where
    D: serde::Deserializer<'de>,
    V: Deserialize<'de>,
{
    struct Records<V>(std::marker::PhantomData<V>);
    impl<'de, V: Deserialize<'de>> serde::de::Visitor<'de> for Records<V> {
        type Value = Map<u32, V>;
        fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
            f.write_str("按 ID 唯一登记的记录")
        }
        fn visit_map<A: serde::de::MapAccess<'de>>(
            self,
            mut input: A,
        ) -> Result<Self::Value, A::Error> {
            let mut records = Map::new();
            while let Some((id, record)) = input.next_entry()? {
                if records.insert(id, record).is_some() {
                    return Err(serde::de::Error::custom(format!("重复 ID {id}")));
                }
            }
            Ok(records)
        }
    }
    deserializer.deserialize_map(Records(std::marker::PhantomData))
}

fn unique_recipes<'de, D: serde::Deserializer<'de>>(
    deserializer: D,
) -> Result<Map<u32, Recipe>, D::Error> {
    #[derive(Deserialize)]
    struct RecipeRecord(
        #[serde(deserialize_with = "unique_records")] Basket,
        #[serde(deserialize_with = "unique_records")] Basket,
        i64,
        u32,
    );
    let recipes: Map<u32, RecipeRecord> = unique_records(deserializer)?;
    Ok(recipes
        .into_iter()
        .map(|(id, RecipeRecord(inputs, outputs, workers, duration))| {
            (id, (inputs, outputs, workers, duration))
        })
        .collect())
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Definition {
    pub entity_kinds: Vec<EntityKind>,
    pub bank_id: u32,
    pub government_id: u32,
    #[serde(deserialize_with = "unique_records")]
    pub labels: Map<u32, Vec<u32>>,
    pub household_count: u32,
    #[serde(deserialize_with = "unique_records")]
    pub households: Map<u32, (i64, i64)>,
    #[serde(deserialize_with = "unique_records")]
    pub enterprises: Map<u32, Enterprise>,
    #[serde(deserialize_with = "unique_recipes")]
    pub recipes: Map<u32, Recipe>,
    pub precision: u32,
    pub rate_precision: u32,
    pub pay_period: u32,
    #[serde(deserialize_with = "unique_records")]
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
        if self
            .labels
            .iter()
            .any(|(&e, labels)| !valid(e) || labels.windows(2).any(|pair| pair[0] >= pair[1]))
        {
            return Err("主体标签引用、顺序或唯一性无效".into());
        }
        if self.pay_period == 0
            || 10_i128.checked_pow(self.rate_precision).is_none()
            || 10_i128.checked_pow(self.precision).is_none()
            || self.tax_ratio.1 <= 0
            || !(0..=self.tax_ratio.1).contains(&self.tax_ratio.0)
        {
            return Err("发薪周期、定点精度或初始税率无效".into());
        }
        if self.initial_mi.len() != cat.n_goods() as usize
            || self
                .initial_mi
                .iter()
                .any(|(&g, &price)| !cat.is_registered(g) || price < 0)
        {
            return Err("初始行情 initial_mi 必须为每种一般商品提供非负单价".into());
        }
        let mut producible = BTreeSet::new();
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
            producible.extend(outputs.keys().copied());
        }
        for (&e, (goods, wage)) in &self.enterprises {
            if !valid(e)
                || e == self.bank_id
                || e == self.government_id
                || *wage < 0
                || goods.windows(2).any(|pair| pair[0] >= pair[1])
                || goods.iter().any(|g| !producible.contains(g))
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
        // ID 可以来自追加的分段名册，不假定家庭与企业的 ID 连续。
        if self.entity_kinds.len() != n as usize
            || u64::from(n) != 3 + u64::from(self.household_count) + self.enterprises.len() as u64
        {
            return Err("主体登记 entity_kinds 与家庭、企业、机构数量不符".into());
        }
        for (index, &kind) in self.entity_kinds.iter().enumerate() {
            let id = index as u32;
            let matches = match kind {
                EntityKind::Sink => id == SINK_ENTITY_ID,
                EntityKind::Bank => id == self.bank_id,
                EntityKind::Government => id == self.government_id,
                EntityKind::Household => self.households.contains_key(&id),
                EntityKind::Enterprise => self.enterprises.contains_key(&id),
            };
            if !matches {
                return Err(format!("主体登记 entity_kinds[{id}] = {kind:?} 与明细不符"));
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

    /// 仅供已校验并冻结的 InitialWorld 读取，避免每次单户查询重扫账本。
    pub(crate) fn immutable_definition(&self) -> Result<&Definition, String> {
        self.definition
            .as_ref()
            .ok_or_else(|| "初始世界缺少定义".into())
    }

    pub fn definition(&self) -> Result<&Definition, String> {
        let def = self.immutable_definition()?;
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
// 小端布局：magic(8), version, n_entities, n_goods，随后为
// 商品：(good_id, delivery_duration, n_labels, [label_id])
// 账本：n_rows, [(entity_id, n_items, [(good_id, 三态 i64)])]
// 定义：字节数 u64, UTF-8 JSON。未标明的整数均为 u32。
// 预检和解码共用一个遍历器，预检时跳过标签、账格及定义，不分配世界。

pub const HOLDING_BYTES: u64 = 4 + 3 * 8;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Preflight {
    pub file_bytes: u64,
    pub entities: u64,
    pub goods: u64,
    pub holdings: u64,
}

fn validate_encoding(w: &World) -> Result<&Definition, String> {
    let definition = w.definition()?;
    definition.validate(w.n_entities, &w.catalogue)?;
    if w.ledger.n_entities() != w.n_entities {
        return Err("世界主体数与账本不一致".into());
    }
    Ok(definition)
}

struct SizeCounter(u64);
impl Write for SizeCounter {
    fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
        self.0 += bytes.len() as u64;
        Ok(bytes.len())
    }
    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

/// 可在分配导出缓冲区前得到精确长度。
pub fn encoded_size(w: &World) -> Result<u64, String> {
    let definition = validate_encoding(w)?;
    // magic、版本、主体数、商品数、账本行数、定义长度
    let mut bytes = SizeCounter(8 + 4 * 4 + 8);
    for g in w.catalogue.good_ids() {
        bytes.0 += 12 + w.catalogue.labels_of(g).len() as u64 * 4;
    }
    let mut last_row = None;
    for (entity, _, _) in w.ledger.slots() {
        if last_row != Some(entity) {
            last_row = Some(entity);
            bytes.0 += 8;
        }
        bytes.0 += HOLDING_BYTES;
    }
    serde_json::to_writer(&mut bytes, definition).map_err(|e| e.to_string())?;
    Ok(bytes.0)
}

pub fn encode_world(w: &World) -> Result<Vec<u8>, String> {
    let definition = validate_encoding(w)?;
    let mut out = Vec::new();
    out.extend_from_slice(WORLD_MAGIC);
    for v in [WORLD_VERSION, w.n_entities, w.catalogue.n_goods()] {
        out.extend_from_slice(&v.to_le_bytes());
    }
    for g in w.catalogue.good_ids() {
        let labels = w.catalogue.labels_of(g);
        let count = u32::try_from(labels.len()).map_err(|_| "商品标签过多")?;
        for v in [g, w.catalogue.delivery_duration(g)?, count] {
            out.extend_from_slice(&v.to_le_bytes());
        }
        for &label in labels {
            out.extend_from_slice(&label.to_le_bytes());
        }
    }

    // 流式遍历非空行，回填行数，不复制整张账本。
    let rows_at = out.len();
    out.extend_from_slice(&0u32.to_le_bytes());
    let mut rows = 0u32;
    let mut slots = w.ledger.slots().peekable();
    while let Some(&(e, _, _)) = slots.peek() {
        rows += 1;
        out.extend_from_slice(&e.to_le_bytes());
        let items_at = out.len();
        out.extend_from_slice(&0u32.to_le_bytes());
        let mut items = 0u32;
        while let Some((_, g, bal)) = slots.next_if(|&(row, _, _)| row == e) {
            items += 1;
            out.extend_from_slice(&g.to_le_bytes());
            for v in bal {
                out.extend_from_slice(&v.to_le_bytes());
            }
        }
        out[items_at..items_at + 4].copy_from_slice(&items.to_le_bytes());
    }
    out[rows_at..rows_at + 4].copy_from_slice(&rows.to_le_bytes());

    let size_at = out.len();
    out.extend_from_slice(&0u64.to_le_bytes());
    serde_json::to_writer(&mut out, definition).map_err(|e| e.to_string())?;
    let size = (out.len() - size_at - 8) as u64;
    out[size_at..size_at + 8].copy_from_slice(&size.to_le_bytes());
    Ok(out)
}

struct Reader<R> {
    input: R,
    left: u64,
}
impl<R: Read + Seek> Reader<R> {
    fn bytes<const N: usize>(&mut self) -> Result<[u8; N], String> {
        self.left = self
            .left
            .checked_sub(N as u64)
            .ok_or("world file truncated")?;
        let mut buf = [0; N];
        self.input.read_exact(&mut buf).map_err(|e| e.to_string())?;
        Ok(buf)
    }
    fn u32(&mut self) -> Result<u32, String> {
        Ok(u32::from_le_bytes(self.bytes()?))
    }
    fn skip(&mut self, bytes: u64) -> Result<(), String> {
        self.left = self.left.checked_sub(bytes).ok_or("world file truncated")?;
        let offset = i64::try_from(bytes).map_err(|_| "世界分段长度溢出")?;
        self.input.seek_relative(offset).map_err(|e| e.to_string())
    }

    fn segments(&mut self, mut world: Option<&mut World>) -> Result<Preflight, String> {
        let file_bytes = self.left;
        if self.bytes::<8>()? != *WORLD_MAGIC {
            return Err("bad world magic，旧 ESEWRLD1 不兼容".into());
        }
        let version = self.u32()?;
        if version != WORLD_VERSION {
            return Err(format!(
                "world version {version} != kernel {WORLD_VERSION}（不做静默转换）"
            ));
        }
        let n = self.u32()?;
        let ng = self.u32()?;
        if n < 3
            || ng > u32::MAX - 1
            || u64::from(ng) * 12 > self.left
            || world.as_ref().is_some_and(|w| w.n_entities != n)
        {
            return Err("世界头部主体或商品数量无效".into());
        }
        let mut last_good = 1;
        for _ in 0..ng {
            let g = self.u32()?;
            let duration = self.u32()?;
            let count = self.u32()?;
            if g <= last_good || u64::from(count) * 4 > self.left {
                return Err("世界商品编号或标签长度无效".into());
            }
            last_good = g;
            if let Some(w) = world.as_mut() {
                let mut labels = Vec::new();
                for _ in 0..count {
                    let label = self.u32()?;
                    if labels.last().is_some_and(|&prev| prev >= label) {
                        return Err("商品标签未按 ID 升序或重复".into());
                    }
                    labels.push(label);
                }
                w.catalogue.register_good(g, &labels, duration)?;
            } else {
                self.skip(u64::from(count) * 4)?;
            }
        }

        let rows = self.u32()?;
        if rows > n || u64::from(rows) * (8 + HOLDING_BYTES) > self.left {
            return Err("账本行数无效".into());
        }
        let mut last_entity = None;
        let mut holdings = 0;
        for _ in 0..rows {
            let e = self.u32()?;
            let count = self.u32()?;
            if e >= n || last_entity.is_some_and(|prev| prev >= e) || count == 0 || count > ng + 1 {
                return Err("账本主体 ID、顺序或条目数量无效".into());
            }
            last_entity = Some(e);
            holdings += u64::from(count);
            if let Some(w) = world.as_mut() {
                let mut last = None;
                for _ in 0..count {
                    let g = self.u32()?;
                    if last.is_some_and(|prev| prev >= g)
                        || (g != MONEY_GOOD_ID && !w.catalogue.is_registered(g))
                    {
                        return Err("账本商品引用或顺序无效".into());
                    }
                    last = Some(g);
                    let mut bal = [0; 3];
                    for value in &mut bal {
                        *value = i64::from_le_bytes(self.bytes()?);
                    }
                    if bal == [0; 3] {
                        return Err("账本条目三态全零".into());
                    }
                    w.ledger.set_balance(e, g, bal)?;
                }
            } else {
                self.skip(u64::from(count) * HOLDING_BYTES)?;
            }
        }
        let definition_bytes = u64::from_le_bytes(self.bytes()?);
        // 每个 ID 至少需要一个带引号的类别名称，最短为 "Sink"。
        if definition_bytes != self.left || definition_bytes < u64::from(n) * 6 {
            return Err("世界定义分段长度与文件或主体数不符".into());
        }
        Ok(Preflight {
            file_bytes,
            entities: n.into(),
            goods: ng.into(),
            holdings,
        })
    }
}

fn inspect<R: Read + Seek>(input: &mut R, file_bytes: u64) -> Result<Preflight, String> {
    Reader {
        input,
        left: file_bytes,
    }
    .segments(None)
}

fn decode<R: Read + Seek>(mut input: R, info: &Preflight) -> Result<World, String> {
    input.rewind().map_err(|e| e.to_string())?;
    let mut reader = Reader {
        input,
        left: info.file_bytes,
    };
    let mut world = World::new(info.entities as u32);
    if reader.segments(Some(&mut world))? != *info {
        return Err("预检后世界内容改变".into());
    }
    let mut json = reader.input.take(reader.left);
    let definition: Definition =
        serde_json::from_reader(&mut json).map_err(|e| format!("世界定义无效 {e}"))?;
    if json.limit() != 0 {
        return Err("世界定义被截断".into());
    }
    definition.validate(world.n_entities, &world.catalogue)?;
    // 文件账本已经包含整户存款，不能再次调用 configure 注资。
    world.definition = Some(definition);
    world.definition()?;
    Ok(world)
}

pub fn decode_world(bytes: &[u8]) -> Result<World, String> {
    let mut input = Cursor::new(bytes);
    let info = inspect(&mut input, bytes.len() as u64)?;
    decode(input, &info)
}

fn open_world(path: &Path) -> Result<(BufReader<File>, Preflight), String> {
    let file = File::open(path).map_err(|e| format!("IO: {e}"))?;
    let metadata = file.metadata().map_err(|e| format!("IO: {e}"))?;
    if !metadata.is_file() {
        return Err("IO: 世界路径必须指向普通文件".into());
    }
    let mut input = BufReader::new(file);
    let info = inspect(&mut input, metadata.len())?;
    Ok((input, info))
}

pub fn preflight(path: &Path) -> Result<Preflight, String> {
    open_world(path).map(|(_, info)| info)
}

/// 预检和解码持有同一个文件句柄。确认前不分配主体、账格或定义。
pub fn load_world_checked(
    path: &Path,
    check: impl FnOnce(&Preflight) -> Result<(), String>,
) -> Result<World, String> {
    let (input, info) = open_world(path)?;
    check(&info)?;
    let world = decode(input, &info)?;
    if world.ledger.entries(SINK_ENTITY_ID).is_empty() {
        Ok(world)
    } else {
        Err("初始世界不能含在途或已消耗资产".into())
    }
}
