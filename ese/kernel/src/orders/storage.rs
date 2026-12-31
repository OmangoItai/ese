//! 槽号只在池内有效。业务遍历始终沿活单链，不能让空页或 HashMap 顺序进入结果。
use super::{Order, OrderStatus};
use std::{
    collections::{BTreeMap, BTreeSet, HashMap},
    sync::{Arc, OnceLock},
};

const PAGE: usize = 256;

#[derive(Clone, Debug)]
struct Slot {
    row: Arc<Order>,
    prev: Option<usize>,
    next: Option<usize>,
    expiry_pos: usize,
}

#[derive(Clone, Debug, Default)]
struct Page {
    slots: Vec<Option<Slot>>,
    free: Vec<u8>,
}

#[derive(Clone, Debug, Default)]
pub(super) struct Slab {
    pages: Vec<Option<Page>>,
    available: BTreeSet<usize>,
    empty: Vec<usize>,
    by_id: HashMap<u64, usize>,
    head: Option<usize>,
    tail: Option<usize>,
}

impl Slab {
    fn slot(&self, pos: usize) -> &Slot {
        self.pages[pos / PAGE].as_ref().unwrap().slots[pos % PAGE]
            .as_ref()
            .unwrap()
    }

    fn slot_mut(&mut self, pos: usize) -> &mut Slot {
        self.pages[pos / PAGE].as_mut().unwrap().slots[pos % PAGE]
            .as_mut()
            .unwrap()
    }

    pub(super) fn get(&self, id: u64) -> Option<&Order> {
        self.by_id.get(&id).map(|&p| self.slot(p).row.as_ref())
    }

    pub(super) fn set_expiry_pos(&mut self, id: u64, index: usize) {
        self.slot_mut(self.by_id[&id]).expiry_pos = index;
    }

    pub(super) fn replace(&mut self, row: Arc<Order>) {
        let pos = self.by_id[&row.order_id];
        self.slot_mut(pos).row = row;
    }

    pub(super) fn insert(&mut self, row: Arc<Order>, expiry_pos: usize) {
        let page = if let Some(&index) = self.available.first() {
            index
        } else {
            let index = self.empty.pop().unwrap_or_else(|| {
                self.pages.push(None);
                self.pages.len() - 1
            });
            self.pages[index] = Some(Page {
                slots: Vec::with_capacity(PAGE),
                free: Vec::new(),
            });
            self.available.insert(index);
            index
        };
        let block = self.pages[page].as_mut().unwrap();
        let index = block.free.pop().map(usize::from).unwrap_or_else(|| {
            block.slots.push(None);
            block.slots.len() - 1
        });
        if block.slots.len() == PAGE && block.free.is_empty() {
            self.available.remove(&page);
        }
        let pos = page * PAGE + index;
        let id = row.order_id;
        block.slots[index] = Some(Slot {
            row,
            prev: self.tail,
            next: None,
            expiry_pos,
        });
        if let Some(last) = self.tail {
            self.slot_mut(last).next = Some(pos);
        } else {
            self.head = Some(pos);
        }
        self.tail = Some(pos);
        let previous = self.by_id.insert(id, pos);
        debug_assert!(previous.is_none());
    }

    pub(super) fn remove(&mut self, id: u64) -> (Arc<Order>, usize) {
        let pos = self.by_id.remove(&id).unwrap();
        let page = pos / PAGE;
        let block = self.pages[page].as_mut().unwrap();
        let slot = block.slots[pos % PAGE].take().unwrap();
        block.free.push((pos % PAGE) as u8);
        if block.free.len() == block.slots.len() {
            self.available.remove(&page);
            self.pages[page] = None;
            self.empty.push(page);
        } else {
            self.available.insert(page);
        }
        if let Some(prev) = slot.prev {
            self.slot_mut(prev).next = slot.next;
        } else {
            self.head = slot.next;
        }
        if let Some(next) = slot.next {
            self.slot_mut(next).prev = slot.prev;
        } else {
            self.tail = slot.prev;
        }
        (slot.row, slot.expiry_pos)
    }

    pub(super) fn len(&self) -> usize {
        self.by_id.len()
    }

    #[cfg(test)]
    pub(super) fn pages(&self) -> usize {
        self.pages.len() - self.empty.len()
    }

    pub(super) fn iter(&self) -> impl Iterator<Item = &Order> {
        let mut pos = self.head;
        std::iter::from_fn(move || {
            let slot = self.slot(pos?);
            pos = slot.next;
            Some(slot.row.as_ref())
        })
    }
}

// ID 按高位到低位分块。每层至多 256 个分支，只复制有改动的路径。
// 最低字节所在叶存有序引用，订单本身仍与 Slab 共享。
#[derive(Debug, Default)]
struct Node {
    len: usize,
    children: BTreeMap<u8, Arc<Node>>,
    rows: Vec<Arc<Order>>,
    // 只在按位置读取时建立该节点的局部前缀和，最多 256 项。
    offsets: OnceLock<Vec<(usize, u8)>>,
}

impl Clone for Node {
    fn clone(&self) -> Self {
        Self {
            len: self.len,
            children: self.children.clone(),
            rows: self.rows.clone(),
            offsets: OnceLock::new(),
        }
    }
}

impl Node {
    fn edit(&mut self, id: u64, bytes: &[u8], row: Option<Arc<Order>>) {
        if bytes.is_empty() {
            let i = self.rows.partition_point(|o| o.order_id < id);
            match row {
                Some(o) if self.rows.get(i).is_some_and(|old| old.order_id == id) => {
                    self.rows[i] = o
                }
                Some(o) => self.rows.insert(i, o),
                None => {
                    self.rows.remove(i);
                }
            }
            self.len = self.rows.len();
            return;
        }
        let key = bytes[0];
        self.offsets.take();
        let child = Arc::make_mut(self.children.entry(key).or_default());
        self.len -= child.len;
        child.edit(id, &bytes[1..], row);
        self.len += child.len;
        if child.len == 0 {
            self.children.remove(&key);
        }
    }

    fn get(&self, id: u64) -> Option<&Order> {
        let mut node = self;
        for key in &id.to_be_bytes()[..7] {
            node = node.children.get(key)?;
        }
        let index = node
            .rows
            .binary_search_by_key(&id, |row| row.order_id)
            .ok()?;
        Some(&node.rows[index])
    }

    fn at(&self, index: usize) -> Option<&Arc<Order>> {
        if index >= self.len {
            return None;
        }
        if !self.rows.is_empty() {
            return self.rows.get(index);
        }
        if self.children.len() == 1 {
            return self.children.first_key_value()?.1.at(index);
        }
        let offsets = self.offsets.get_or_init(|| {
            let mut start = 0;
            self.children
                .iter()
                .map(|(&key, child)| {
                    let range = (start, key);
                    start += child.len;
                    range
                })
                .collect()
        });
        let (start, key) = offsets[offsets.partition_point(|&(start, _)| start <= index) - 1];
        self.children[&key].at(index - start)
    }

    fn iter(&self) -> Box<dyn Iterator<Item = &Arc<Order>> + '_> {
        if !self.rows.is_empty() {
            Box::new(self.rows.iter())
        } else {
            Box::new(self.children.values().flat_map(|child| child.iter()))
        }
    }
}

#[derive(Clone, Debug, Default)]
pub(crate) struct OpenOrders([Arc<Node>; 3]);

impl OpenOrders {
    pub(crate) fn len(&self, group: usize) -> usize {
        self.0[group].len
    }

    pub(crate) fn group(&self, index: usize) -> impl Iterator<Item = &Order> {
        self.group_shared(index).map(AsRef::as_ref)
    }

    pub(crate) fn group_shared(&self, index: usize) -> impl Iterator<Item = &Arc<Order>> {
        self.0[index].iter()
    }

    #[allow(dead_code)] // 原生宿主的试算入口也使用这份只读视图。
    pub(crate) fn get(&self, id: u64) -> Option<&Order> {
        self.0.iter().find_map(|g| g.get(id))
    }

    pub(crate) fn get_in_group(&self, group: usize, id: u64) -> Option<&Order> {
        self.0[group].get(id)
    }

    pub(crate) fn at(&self, group: usize, index: usize) -> Option<&Arc<Order>> {
        self.0[group].at(index)
    }

    pub(crate) fn put(&mut self, order: Arc<Order>) {
        debug_assert_eq!(order.status, OrderStatus::Open);
        let group = crate::market::category(order.good_id);
        let id = order.order_id;
        Arc::make_mut(&mut self.0[group]).edit(id, &id.to_be_bytes()[..7], Some(order));
    }

    pub(super) fn remove(&mut self, order: &Order) {
        let group = crate::market::category(order.good_id);
        let id = order.order_id;
        Arc::make_mut(&mut self.0[group]).edit(id, &id.to_be_bytes()[..7], None);
    }
}
