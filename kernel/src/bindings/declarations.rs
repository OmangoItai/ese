use crate::{Declarations, Listing};
use pyo3::exceptions::{PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyDict;
// ---------- 声明解析：键缺省 vs 键读不出来（第 9 批修订） ----------
//
// 决策函数返回的声明是一个 Python 字典。解析时只有两种结果，没有第三种：
//
//   键不存在        -> 用缺省值（调用方可以不写这一项）
//   键存在但读不出  -> 立刻报错，指出哪个键、期望什么、实到什么、哪一条出问题
//
// 「读不出来」一律是接线错：要么键名打错，要么策略返回的结构与约定不一致。
// 这种情况不能静默跳过——跳过之后程序照常跑完，只是什么都没做，比崩掉更难查。

/// 挂单声明只给商品、量、价区间、挂单截止及自身一方 ID；不接受结算时间。
/// 方向由 `seller_id` 与 `buyer_id` 哪一栏非零决定。
const LISTING_KEYS: [&str; 8] = [
    "duration",
    "good_id",
    "qty",
    "price_min",
    "price_max",
    "deleted_at",
    "seller_id",
    "buyer_id",
];

/// 报一条「键存在但读不出来」的错，把四个信息一次讲清。
fn decl_type_error(key: &str, expected: &str, got: &PyAny, tick: u32) -> PyErr {
    let actual = got
        .get_type()
        .name()
        .map(|n| n.to_string())
        .unwrap_or_else(|_| "<unknown>".to_string());
    let repr = got
        .repr()
        .map(|r| r.to_string())
        .unwrap_or_else(|_| "<unrepresentable>".to_string());
    let repr = if repr.chars().count() > 80 {
        let head: String = repr.chars().take(80).collect();
        format!("{}…", head)
    } else {
        repr
    };
    PyTypeError::new_err(format!(
        "tick {} 的决策声明里 `{}` 读不出来：期望 {}，实际是 {} = {}。\
         这通常意味着策略函数返回的结构与内核约定不一致（键名或元素结构对不上）。",
        tick, key, expected, actual, repr
    ))
}

/// 取一个可选键：不存在 -> `None`；存在但类型不对 -> 报错。
fn decl_get<'a>(decl: &'a PyDict, key: &str, _tick: u32) -> PyResult<Option<&'a PyAny>> {
    // 这个 pyo3 版本的 get_item 返回 Result<Option<_>, PyErr>；这里把它收成
    // `Option`，让「键不存在」与「取键出错」在调用点上是同一个分支（都不会发生）。
    Ok(decl.get_item(key).ok().flatten())
}

/// 解析一条挂出单声明。
/// 一条挂单声明。方向不写在声明里，由**哪一栏非零**决定（design 1.3）：
/// 声明给 `seller_id` 就是卖方单，给 `buyer_id` 就是买方单，两个都给或都不给都报错。
/// 所以声明里既没有 `side`，也不需要「这个函数是买还是卖」这类上下文——
/// 主体在一次 `decide` 里把买卖混在一起给，内核逐条看哪一栏非零。
fn decl_listing(it: &PyDict, idx: usize, tick: u32) -> PyResult<Listing> {
    // 先查有没有多余键：写了 side 这类键说明「以为方向能自己指定」，必须报错。
    for (k, _) in it.iter() {
        let k: String = k.extract().map_err(|_| {
            PyTypeError::new_err(format!("tick {} 的 `listings[{}]` 有非字符串键", tick, idx))
        })?;
        if !LISTING_KEYS.contains(&k.as_str()) {
            return Err(PyValueError::new_err(format!(
                "tick {} 的 `listings[{}]` 里有未知键 `{}`。一条挂单声明只接受 {}。\
                 （方向不写在声明里：买方单由「挂买单」函数产出，卖方单由「挂卖单」函数产出）",
                tick,
                idx,
                k,
                LISTING_KEYS.join(" / ")
            )));
        }
    }
    // 逐字段读；每个字段缺失都是错——一条挂单声明少一个字段，整条都不成立。
    let field = |name: &str, expected: &str| -> PyResult<&PyAny> {
        it.get_item(name).ok().flatten().ok_or_else(|| {
            PyTypeError::new_err(format!(
                "tick {} 的 `listings[{}]` 缺字段 `{}`（期望 {}）。\
                 一条挂出单声明必须给全 {}。",
                tick,
                idx,
                name,
                expected,
                LISTING_KEYS.join(" / ")
            ))
        })
    };
    // 方向：给 seller_id 就是卖方单，给 buyer_id 就是买方单。
    let one_of = |name: &str| -> PyResult<Option<u32>> {
        match it.get_item(name).ok().flatten() {
            None => Ok(None),
            Some(v) => {
                if !v.is_exact_instance_of::<pyo3::types::PyLong>() {
                    return Err(decl_type_error(name, "u32", v, tick));
                }
                let n: i64 = v.extract().map_err(|_| {
                    decl_type_error(&format!("listings[].{}", name), "u32", v, tick)
                })?;
                u32::try_from(n).map(Some).map_err(|e| {
                    PyValueError::new_err(format!(
                        "tick {} 的 `listings[{}].{}` 必须是 u32：{}",
                        tick, idx, name, e
                    ))
                })
            }
        }
    };
    let (seller_id, buyer_id) = match (one_of("seller_id")?, one_of("buyer_id")?) {
        (Some(s), None | Some(0)) => (s, 0),
        (None | Some(0), Some(b)) => (0, b),
        (Some(s), Some(b)) => {
            return Err(PyValueError::new_err(format!(
                "tick {} 的 `listings[{}]` 同时给了 seller_id={} 与 buyer_id={}；\
                 挂出单只填自己这一方，另一方留空（design 1.3）",
                tick, idx, s, b
            )))
        }
        (None, None) => {
            return Err(PyValueError::new_err(format!(
                "tick {} 的 `listings[{}]` 既没给 seller_id 也没给 buyer_id；\
                 一条挂出单必须且只能填一方",
                tick, idx
            )))
        }
    };
    let num = |name: &str, expected: &str| -> PyResult<i64> {
        let v = field(name, expected)?;
        if !v.is_exact_instance_of::<pyo3::types::PyLong>() {
            return Err(decl_type_error(name, expected, v, tick));
        }
        v.extract()
            .map_err(|_| decl_type_error(&format!("listings[].{}", name), expected, v, tick))
    };
    let good_id = u32::try_from(num("good_id", "u32")?).map_err(|e| {
        PyValueError::new_err(format!(
            "tick {} 的 `listings[{}].good_id` 必须是 u32：{}",
            tick, idx, e
        ))
    })?;
    let deleted_at = u32::try_from(num("deleted_at", "u32")?).map_err(|e| {
        PyValueError::new_err(format!(
            "tick {} 的 `listings[{}].deleted_at` 必须是 u32：{}",
            tick, idx, e
        ))
    })?;
    Ok(Listing {
        duration: one_of("duration")?,
        good_id,
        seller_id,
        buyer_id,
        qty: num("qty", "i64")?,
        price_min: num("price_min", "i64")?,
        price_max: num("price_max", "i64")?,
        deleted_at,
    })
}

/// 把某个策略函数的返回值校验成 dict，并检查它只用了这份函数允许的键。
///
/// 用户要写的函数是分开的（design 3.1）：挂买单、挂卖单、政府各返回各的。
/// 每个函数允许的键不同，用错键名/用错函数一律当场报错——静默跳过会让「策略没接上」
/// 看起来像「策略什么都没做」。
fn decl_dict<'a>(
    decl: &'a PyAny,
    tick: u32,
    fn_name: &str,
    allowed: &[&str],
) -> PyResult<&'a PyDict> {
    let d: &PyDict = decl
        .downcast()
        .map_err(|_| decl_type_error(&format!("（{} 的返回值）", fn_name), "dict", decl, tick))?;
    for (k, _) in d.iter() {
        let k: String = k.extract().map_err(|_| {
            PyTypeError::new_err(format!(
                "tick {} 的 {} 返回里有非字符串键 {}，只接受 {}",
                tick,
                fn_name,
                k.repr().map(|r| r.to_string()).unwrap_or_default(),
                allowed.join(" / ")
            ))
        })?;
        if !allowed.contains(&k.as_str()) {
            return Err(PyValueError::new_err(format!(
                "tick {} 的 {} 返回里有未知键 `{}`。这个函数只接受 {}。\
                 （键名打错会静默变成「没声明」，所以这里直接报错）",
                tick,
                fn_name,
                k,
                allowed.join(" / ")
            )));
        }
    }
    Ok(d)
}

/// 解析 `decide`（2.1 报单）的返回值：`listings` 与 `cancels` 两个键。
///
/// 买卖混在一份里：每条挂单自己带 `seller_id` 或 `buyer_id`，内核看哪一栏非零定方向，
/// 不需要「这个函数是买还是卖」这类上下文（design 3.1）。
pub(super) fn parse_decide(decl: &PyAny, tick: u32, custom: bool) -> PyResult<Declarations> {
    const KEYS: [&str; 4] = ["listings", "cancels", "layoffs", "production"];
    let d = decl_dict(decl, tick, "报单策略（decide）", &KEYS)?;
    let mut ds = Declarations::default();
    if let Some(v) = d.get_item("layoffs")? {
        ds.layoffs = v.extract()?;
    }
    if let Some(v) = d.get_item("production")? {
        ds.production = v.extract()?;
    }
    if custom {
        return Ok(ds);
    }
    if let Some(v) = decl_get(d, "listings", tick)? {
        let items: Vec<&PyAny> = v
            .extract()
            .map_err(|_| decl_type_error("decide 的 listings", "list[dict]", v, tick))?;
        for (idx, it) in items.into_iter().enumerate() {
            let it: &PyDict = it
                .downcast()
                .map_err(|_| decl_type_error(&format!("listings[{}]", idx), "dict", it, tick))?;
            ds.listings.push(decl_listing(it, idx, tick)?);
        }
    }
    if let Some(v) = decl_get(d, "cancels", tick)? {
        ds.cancels = v
            .extract()
            .map_err(|_| decl_type_error("cancels", "list[int]（order_id）", v, tick))?;
    }
    Ok(ds)
}

/// 解析「政府」策略（2.2 制定政策）的返回值：`tax_ratio` / `gov_next`。
///
pub(super) fn parse_gov_decl(
    decl: &PyAny,
    tick: u32,
    bank_id: u32,
    government_id: u32,
) -> PyResult<Declarations> {
    const KEYS: [&str; 2] = ["tax_ratio", "gov_next"];
    let d = decl_dict(decl, tick, "政府策略", &KEYS)?;
    let mut ds = Declarations {
        tax_ratio: (0, 1),
        government_id,
        bank_id,
        ..Default::default()
    };

    // tax_ratio
    if let Some(v) = decl_get(d, "tax_ratio", tick)? {
        ds.tax_ratio = v
            .extract()
            .map_err(|_| decl_type_error("tax_ratio", "(int, int) 且分母 > 0", v, tick))?;
        if ds.tax_ratio.1 <= 0 {
            return Err(PyValueError::new_err(format!(
                "tick {} 的 `tax_ratio` 分母必须 > 0，收到 ({}, {})。\
                 不抽税请写 (0, 1)，不要写 (0, 0)。",
                tick, ds.tax_ratio.0, ds.tax_ratio.1
            )));
        }
    }

    // gov_next
    if let Some(v) = decl_get(d, "gov_next", tick)? {
        let g: &PyDict = v
            .downcast()
            .map_err(|_| decl_type_error("gov_next", "dict[str, int]", v, tick))?;
        for (k, val) in g.iter() {
            let k: String = k
                .extract()
                .map_err(|_| decl_type_error("gov_next 的键", "str", k, tick))?;
            let val: i64 = val
                .extract()
                .map_err(|_| decl_type_error(&format!("gov_next[{:?}]", k), "int", val, tick))?;
            ds.gov_next.push((k, val));
        }
    }

    Ok(ds)
}
