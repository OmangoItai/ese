use crate::USER_GOOD_ID_START;
// ---------- 商品目录（design 1.2） ----------
//
// 加载期一次性建好正反两向索引，运行时只读。
// 两向索引都用「去重 + 升序」的数组，因此 getLabelById / getIdByLabel 直接切片返回，
// 不需要每次查询再排序或去重；查询成本 O(k)，k 是命中条数，不扫全表。
#[derive(Clone, Debug, serde::Serialize, serde::Deserialize)]
pub struct GoodsCatalogue {
    labels_by_good: std::collections::BTreeMap<u32, Vec<u32>>,
    delivery_durations: std::collections::BTreeMap<u32, u32>,
    goods_by_label: std::collections::BTreeMap<u32, Vec<u32>>,
    /// 已登记的用户商品 id 总数（不含货币 id 0）。
    n_goods: u32,
}

impl Default for GoodsCatalogue {
    fn default() -> Self {
        Self::new()
    }
}

impl GoodsCatalogue {
    pub fn new() -> Self {
        Self {
            labels_by_good: Default::default(),
            delivery_durations: Default::default(),
            goods_by_label: Default::default(),
            n_goods: 0,
        }
    }

    pub fn register_good(
        &mut self,
        good_id: u32,
        labels: &[u32],
        delivery_duration: u32,
    ) -> Result<(), String> {
        if good_id < USER_GOOD_ID_START {
            return Err(format!(
                "good_id {} 为现金或劳动力保留，用户商品必须从 {} 起",
                good_id, USER_GOOD_ID_START
            ));
        }
        if self.is_registered(good_id) {
            return Err(format!("重复 good_id {}", good_id));
        }
        let mut sorted = labels.to_vec();
        sorted.sort_unstable();
        sorted.dedup();

        for &lab in &sorted {
            let ids = self.goods_by_label.entry(lab).or_default();
            ids.insert(ids.partition_point(|&v| v < good_id), good_id);
        }
        self.labels_by_good.insert(good_id, sorted);
        self.delivery_durations.insert(good_id, delivery_duration);
        self.n_goods += 1;
        Ok(())
    }

    pub(crate) fn validate(&self) -> Result<(), String> {
        let mut expected = Self::new();
        for (&good, labels) in &self.labels_by_good {
            expected.register_good(good, labels, self.delivery_duration(good)?)?;
        }
        if self.n_goods != expected.n_goods
            || self.labels_by_good != expected.labels_by_good
            || self.goods_by_label != expected.goods_by_label
            || self.delivery_durations != expected.delivery_durations
        {
            return Err("存档商品目录索引不一致".into());
        }
        Ok(())
    }

    pub(crate) fn good_ids(&self) -> impl Iterator<Item = u32> + '_ {
        self.delivery_durations.keys().copied()
    }

    pub fn n_goods(&self) -> u32 {
        self.n_goods
    }

    /// 商品 -> 标签。查不到（未登记 / 是货币）返回空。
    pub fn labels_of(&self, good_id: u32) -> &[u32] {
        self.labels_by_good
            .get(&good_id)
            .map(|v| v.as_slice())
            .unwrap_or(&[])
    }

    /// 标签 -> 商品。查不到返回空。
    pub fn goods_with_label(&self, label_id: u32) -> &[u32] {
        self.goods_by_label
            .get(&label_id)
            .map(|v| v.as_slice())
            .unwrap_or(&[])
    }

    /// 按商品 ID 读取交付时长；未登记（含货币）报错，不猜缺省时长。
    pub fn delivery_duration(&self, good_id: u32) -> Result<u32, String> {
        if !self.is_registered(good_id) {
            return Err(format!("good_id {} 未在目录登记", good_id));
        }
        Ok(self.delivery_durations[&good_id])
    }

    /// 校验 good_id 是否在目录里（供订单 / 库存写入前检查）。
    pub fn is_registered(&self, good_id: u32) -> bool {
        self.delivery_durations.contains_key(&good_id)
    }
}
