//! 交付按绝对轮次取批。存档保持 v9 的有序 [tick, id] 数组。
use serde::{ser::SerializeStruct, Deserialize, Serialize, Serializer};
use std::collections::BTreeMap;

#[derive(Clone, Debug, Default, Deserialize)]
#[serde(try_from = "Wire")]
pub struct ClearingTable {
    batches: BTreeMap<u32, Vec<u64>>,
    len: usize,
}

#[derive(Deserialize)]
struct Wire {
    entries: Vec<(u32, u64)>,
}

impl TryFrom<Wire> for ClearingTable {
    type Error = String;
    fn try_from(w: Wire) -> Result<Self, String> {
        if w.entries.windows(2).any(|p| p[0] >= p[1]) {
            return Err("A3 清算轮次或 ID 重复、乱序".into());
        }
        let mut table = Self::new();
        for (t, id) in w.entries {
            table.insert(t, id);
        }
        Ok(table)
    }
}
impl Serialize for ClearingTable {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        struct Entries<'a>(&'a ClearingTable);
        impl Serialize for Entries<'_> {
            fn serialize<T: Serializer>(&self, serializer: T) -> Result<T::Ok, T::Error> {
                serializer.collect_seq(self.0.iter())
            }
        }
        let mut state = serializer.serialize_struct("Wire", 1)?;
        state.serialize_field("entries", &Entries(self))?;
        state.end()
    }
}

impl ClearingTable {
    pub fn new() -> Self {
        Self::default()
    }
    pub fn insert(&mut self, tick: u32, id: u64) {
        let batch = self.batches.entry(tick).or_default();
        if batch.last().is_none_or(|&last| last < id) {
            batch.push(id);
        } else {
            match batch.binary_search(&id) {
                Ok(_) => return,
                Err(pos) => batch.insert(pos, id),
            }
        }
        self.len += 1;
    }
    pub fn due_at(&self, tick: u32) -> Vec<u64> {
        self.batches.get(&tick).cloned().unwrap_or_default()
    }
    pub(crate) fn take(&mut self, tick: u32) -> Vec<u64> {
        let batch = self.batches.remove(&tick).unwrap_or_default();
        self.len -= batch.len();
        batch
    }
    pub fn remove(&mut self, tick: u32, id: u64) -> bool {
        let Some(batch) = self.batches.get_mut(&tick) else {
            return false;
        };
        let Ok(pos) = batch.binary_search(&id) else {
            return false;
        };
        batch.remove(pos);
        if batch.is_empty() {
            self.batches.remove(&tick);
        }
        self.len -= 1;
        true
    }
    pub fn len(&self) -> usize {
        self.len
    }
    pub fn is_empty(&self) -> bool {
        self.len == 0
    }
    pub(crate) fn iter(&self) -> impl Iterator<Item = (u32, u64)> + '_ {
        self.batches
            .iter()
            .flat_map(|(&t, b)| b.iter().map(move |&id| (t, id)))
    }
    pub fn entries(&self) -> Vec<(u32, u64)> {
        self.iter().collect()
    }
}
