//! 公开版本共享未写入的块。只在旧版本仍被引用时分离被写的块和行。
use super::Map;
use serde::{Deserialize, Deserializer, Serialize, Serializer};
use std::sync::Arc;

#[derive(Clone)]
pub(crate) struct Pages<K, V> {
    blocks: Map<u64, Arc<Map<K, Arc<V>>>>,
    len: usize,
}

impl<K, V> Default for Pages<K, V> {
    fn default() -> Self {
        Self {
            blocks: Map::new(),
            len: 0,
        }
    }
}

impl<K: Copy + Ord + Into<u64>, V> Pages<K, V> {
    pub(crate) fn len(&self) -> usize {
        self.len
    }
    pub(crate) fn keys(&self) -> impl Iterator<Item = &K> {
        self.blocks.values().flat_map(|block| block.keys())
    }
    pub(super) fn values(&self) -> impl Iterator<Item = &V> {
        self.blocks
            .values()
            .flat_map(|block| block.values().map(Arc::as_ref))
    }
    fn page(id: K) -> u64 {
        id.into() >> 8
    }
    pub(crate) fn get(&self, id: &K) -> Option<&V> {
        self.blocks.get(&Self::page(*id))?.get(id).map(Arc::as_ref)
    }
    pub(super) fn get_mut(&mut self, id: &K) -> Option<&mut V>
    where
        V: Clone,
    {
        let block = self.blocks.get_mut(&Self::page(*id))?;
        Arc::make_mut(block).get_mut(id).map(Arc::make_mut)
    }
    pub(super) fn insert(&mut self, id: K, value: V) {
        let block = self.blocks.entry(Self::page(id)).or_default();
        if Arc::make_mut(block).insert(id, Arc::new(value)).is_none() {
            self.len += 1;
        }
    }
    pub(super) fn remove(&mut self, id: &K) {
        let n = Self::page(*id);
        if let Some(block) = self.blocks.get_mut(&n) {
            if Arc::make_mut(block).remove(id).is_some() {
                self.len -= 1;
            }
            if block.is_empty() {
                self.blocks.remove(&n);
            }
        }
    }
}

impl<K: Copy + Ord + Into<u64>, V> std::ops::Index<&K> for Pages<K, V> {
    type Output = V;
    fn index(&self, id: &K) -> &V {
        self.get(id).expect("全局信息行不存在")
    }
}

impl<K: Serialize, V: Serialize> Serialize for Pages<K, V> {
    fn serialize<S: Serializer>(&self, out: S) -> Result<S::Ok, S::Error> {
        out.collect_map(self.blocks.values().flat_map(|block| block.iter()))
    }
}
impl<'de, K: Deserialize<'de> + Copy + Ord + Into<u64>, V: Deserialize<'de>> Deserialize<'de>
    for Pages<K, V>
{
    fn deserialize<D: Deserializer<'de>>(data: D) -> Result<Self, D::Error> {
        let mut result = Self::default();
        for (id, row) in Map::<K, V>::deserialize(data)? {
            result.insert(id, row);
        }
        Ok(result)
    }
}
