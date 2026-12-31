//! R6.1 uses the complete WorldDefinition input (kernel-world §1.1).
//! All quantities are constants. There are no random draws during generation.
use crate::{world::load_world_checked, Definition, EntityKind, World};
use std::{
    collections::BTreeMap,
    fs::File,
    io::{Read, Write},
    mem::size_of,
    path::Path,
};

pub const SEED: u64 = 42;
pub const RAW: u32 = 2;
pub const PRODUCT: u32 = 3;
pub const RECIPE: u32 = 0;
pub const M: i64 = i64::MAX;
pub const T: i64 = u32::MAX as i64 - 1;
pub const CASH: i64 = M - 1;

// Loader §3.2, specialized to two goods, one recipe and one label per active subject.
// Like the native host, keep the executable independent of the Python binding.
fn confirm(stage: &str, n: u32, bytes: Option<u64>, confirmed: bool) -> Result<(), String> {
    type Holding = (u32, [i64; 3]);
    let e = u128::from(n) + 3;
    let h = 2 * u128::from(n) + u128::from(n / 6);
    let r = if stage == "load" {
        0
    } else {
        u128::from(n) + u128::from(n / 6) + 3
    };
    let d = bytes
        .map(u128::from)
        .unwrap_or(2048 + 160 * e + 192 + 36 * h + 128 * r);
    let base = (16 << 20)
        + (size_of::<(Vec<Holding>, u64)>() as u128 + 384) * e
        + 2 * 1024
        + 4 * size_of::<Holding>() as u128 * h
        + 192 * r;
    let runtime = 3 * base + 512 * e + 128 * h;
    let peak = match stage {
        "startup" => runtime,
        "load" => (base + 4 * d).max(runtime) + 32 * d,
        _ => (base + 4 * d).max(runtime),
    };
    if peak >= 1_000_000_000 {
        eprintln!("R6.1 {stage} estimate={peak} bytes confirm_large={confirmed}");
        if !confirmed {
            return Err(format!(
                "RESOURCE_CONFIRMATION_REQUIRED: {stage} {peak} bytes"
            ));
        }
    }
    Ok(())
}

fn dimensions(n: u32) -> Result<(u32, u32), String> {
    if n < 14 || n % 6 != 2 {
        return Err("R6.1 requires at least two firms and H = 5F + 2".into());
    }
    let entities = n.checked_add(3).ok_or("entity count overflow")?;
    Ok((entities, n - n / 6))
}

// Same FNV-1a over encoded world bytes as bindings::world::world_fingerprint.
fn fingerprint(mut input: impl Read) -> Result<String, String> {
    let mut hash = 0xcbf29ce484222325u64;
    let mut buffer = [0; 64 * 1024];
    loop {
        let count = input.read(&mut buffer).map_err(|e| e.to_string())?;
        if count == 0 {
            return Ok(format!("fnv1a64:{hash:016x}"));
        }
        for &byte in &buffer[..count] {
            hash = (hash ^ u64::from(byte)).wrapping_mul(0x100000001b3);
        }
    }
}

pub fn generate(path: &Path, n: u32, confirmed: bool) -> Result<String, String> {
    let (entities, households) = dimensions(n)?;
    confirm("generate", n, None, confirmed)?;
    let mut world = World::new(entities);
    for good in [RAW, PRODUCT] {
        world.catalogue.register_good(good, &[], 0)?;
    }
    let mut def = Definition {
        entity_kinds: Vec::with_capacity(entities as usize),
        bank_id: 1,
        government_id: 2,
        // Hot and native strategies select exactly the same N participants.
        labels: (3..entities).map(|id| (id, vec![1])).collect(),
        household_count: households,
        households: BTreeMap::new(),
        enterprises: BTreeMap::new(),
        recipes: BTreeMap::from([(
            RECIPE,
            (
                BTreeMap::from([(RAW, 1)]),
                BTreeMap::from([(PRODUCT, 1)]),
                1,
                0,
            ),
        )]),
        precision: 0,
        rate_precision: 6,
        pay_period: 1,
        initial_mi: BTreeMap::from([(RAW, 0), (PRODUCT, 0)]),
        tax_ratio: (0, 1),
    };
    def.entity_kinds
        .extend([EntityKind::Sink, EntityKind::Bank, EntityKind::Government]);
    for id in 3..3 + households {
        def.entity_kinds.push(EntityKind::Household);
        def.households.insert(id, (4, CASH));
        world.seed_holding(id, PRODUCT, M)?;
    }
    for id in 3 + households..entities {
        def.entity_kinds.push(EntityKind::Enterprise);
        def.enterprises.insert(id, (vec![PRODUCT], 0));
        world.seed_money(id, CASH)?;
        world.seed_holding(id, RAW, M)?;
        world.seed_holding(id, PRODUCT, M - T)?;
    }
    // Household deposits are posted exactly once, by configure().
    world.configure(def)?;
    let size = crate::world::encoded_size(&world)?;
    confirm("export", n, Some(size), confirmed)?;
    let bytes = crate::world::encode_world(&world)?;
    drop(world);
    if bytes.len() as u64 != size {
        return Err("R6.1 world size changed during encoding".into());
    }
    let id = fingerprint(&bytes[..])?;
    let dir = path.parent().ok_or("missing output directory")?;
    let mut tmp = tempfile::NamedTempFile::new_in(dir).map_err(|e| e.to_string())?;
    tmp.write_all(&bytes).map_err(|e| e.to_string())?;
    tmp.as_file().sync_all().map_err(|e| e.to_string())?;
    tmp.into_temp_path()
        .persist_noclobber(path)
        .map_err(|e| e.to_string())?;
    if File::open(dir).and_then(|d| d.sync_all()).is_err() {
        eprintln!("R6.1 directory sync unavailable, power-loss durability unknown");
    }
    Ok(id)
}

pub fn load(path: &Path, n: u32, expected: &str, confirmed: bool) -> Result<World, String> {
    let (entities, households) = dimensions(n)?;
    let world = load_world_checked(path, |info| {
        if info.entities != u64::from(entities)
            || info.goods != 2
            || info.holdings != 2 * u64::from(n) + u64::from(n / 6)
        {
            return Err("R6.1 initial world dimensions differ".into());
        }
        confirm("load", n, Some(info.file_bytes), confirmed)?;
        if fingerprint(File::open(path).map_err(|e| e.to_string())?)? != expected {
            return Err("R6.1 initial world fingerprint differs".into());
        }
        Ok(())
    })?;
    let def = world.immutable_definition()?;
    if def.household_count != households
        || def.enterprises.len() != (n / 6) as usize
        || def.labels.keys().copied().ne(3..entities)
        || def.labels.values().any(|labels| labels.as_slice() != [1])
        || def.households.keys().copied().ne(3..3 + households)
        || def.enterprises.keys().copied().ne(3 + households..entities)
        || def.households.values().any(|&pair| pair != (4, CASH))
        || def
            .enterprises
            .values()
            .any(|(products, wage)| products.as_slice() != [PRODUCT] || *wage != 0)
    {
        return Err("R6.1 initial roster differs".into());
    }
    for id in 3..entities {
        let firm = id >= 3 + households;
        if world.ledger.states_of(id, 0) != [CASH, 0, 0]
            || world.ledger.states_of(id, RAW) != [if firm { M } else { 0 }, 0, 0]
            || world.ledger.states_of(id, PRODUCT) != [if firm { M - T } else { M }, 0, 0]
        {
            return Err(format!("R6.1 invalid initial holdings for {id}"));
        }
    }
    confirm("startup", n, None, confirmed)?;
    Ok(world)
}
