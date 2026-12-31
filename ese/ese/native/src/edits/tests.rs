use super::*;
use crate::{
    policy::Native,
    values::{Value, V},
    Context, Program,
};

struct Example;

#[derive(Default, Debug, PartialEq, Eq)]
struct Counts {
    reads: usize,
    full: usize,
    selected: usize,
    conversions: usize,
}

thread_local! {
    static PROBE: std::cell::RefCell<Counts> = std::cell::RefCell::new(Counts::default());
}

pub(super) fn read(path: &[Json]) {
    PROBE.with_borrow_mut(|c| {
        c.reads += 1;
        if path.is_empty() {
            c.full += 1;
        }
    });
}

pub(super) fn selected_scalar() {
    PROBE.with_borrow_mut(|c| c.selected += 1);
}

pub(super) fn converted_scalar() {
    PROBE.with_borrow_mut(|c| c.conversions += 1);
}

fn counts() -> Counts {
    PROBE.with_borrow_mut(std::mem::take)
}

impl Program for Example {
    fn entries(&self) -> &'static [&'static str] {
        &["allocate", "market"]
    }
    fn decisions(&self) -> &'static [crate::Rule] {
        &[]
    }
    fn priority(&self) -> &'static [(u32, u64)] {
        &[]
    }
    fn macros(&self) -> &'static [crate::Macro] {
        &[]
    }
    fn invoke(&self, _: &mut Context<'_>, _: &str, _: Vec<Value>) -> V {
        panic!("暂停查询不调用策略")
    }
}

fn example() -> State {
    let data = include_str!("../../../../docs/design/vectors/small-v9-t1.json");
    State::restore(data, "1", &Native::new(&Example, true)).unwrap()
}

#[test]
fn rc1k_single_watermark_query_and_ten_thousand_rules_are_local() {
    let state = example();
    let mut edits = Edits::default();
    let watermark = |edits: &mut Edits| {
        let request = json!({"path":["book","next_id"]});
        assert_eq!(
            edits.command(&state, false, "get", &request).unwrap(),
            Some(json!(1))
        );
        assert_eq!(
            counts(),
            Counts {
                reads: 1,
                selected: 1,
                ..Default::default()
            }
        );
    };
    counts();
    watermark(&mut edits);
    let paths = (0..10_000)
        .rev()
        .map(|i| json!(["gov", format!("k{i}")]))
        .collect::<Vec<_>>();
    let items = paths
        .iter()
        .rev()
        .enumerate()
        .map(|(i, p)| json!({"path":p,"value":i}))
        .collect::<Vec<_>>();
    assert_eq!(
        edits.command(&state, false, "set_many", &json!({"items":items})),
        Ok(None)
    );
    assert_eq!(counts(), Counts::default());
    watermark(&mut edits);
    let values = edits
        .command(&state, false, "get_many", &json!({"paths":paths}))
        .unwrap()
        .unwrap();
    assert_eq!(values, json!((0..10_000).rev().collect::<Vec<_>>()));
    assert_eq!(
        counts(),
        Counts {
            reads: 10_000,
            ..Default::default()
        }
    );
    // 正对照，确认受测计数能观察到完整导出和按需换算。
    let full = edits.materialize(&state).unwrap();
    assert_eq!(full["gov"].as_object().unwrap().len(), 10_000);
    assert_eq!(counts().full, 1);
    let price = edits
        .command(&state, true, "get", &json!({"path":["mi","2"]}))
        .unwrap();
    assert_eq!(price, Some(json!("2.46")));
    assert_eq!(
        counts(),
        Counts {
            reads: 1,
            selected: 1,
            conversions: 1,
            full: 0
        }
    );
}

#[test]
fn malformed_paths_and_overflow_leave_earlier_edits_intact() {
    let state = example();
    let mut edits = Edits::default();
    let a = json!(["ledger", "rows", 3, 0, "bal", 0]);
    edits
        .command(&state, true, "set", &json!({"path":a,"value":"56.50"}))
        .unwrap();
    assert_eq!(edits.error_path().as_ref(), a.as_array());
    let saved = edits.materialize(&state).unwrap();
    for (path, value, code) in [
        (
            json!(["ledger", "rows", 6, 0, "bal", 0]),
            json!(-1),
            "INVALID_VALUE",
        ),
        (
            json!(["ledger", "rows", 6, 0, "bal", 0]),
            json!("1e30"),
            "INVALID_VALUE",
        ),
        (json!(["ledger", "rows", 99]), json!([]), "INVALID_PATH"),
        (json!(["ledger", "rows", false]), json!([]), "INVALID_PATH"),
        (json!(["mi", 2]), json!(1), "INVALID_PATH"),
        (json!(["tick"]), json!(4294967296u64), "INVALID_VALUE"),
    ] {
        let err = edits
            .command(
                &state,
                true,
                "set_many",
                &json!({"items":[
                    {"path":a,"value":56},{"path":path,"value":value},{"path":a,"value":59}
                ]}),
            )
            .unwrap_err();
        assert_eq!(err["code"], code);
        assert_eq!(err["index"], 1);
        assert_eq!(err["tick"], 2);
        assert_eq!(err["path"], path);
        assert_eq!(edits.materialize(&state).unwrap(), saved);
    }
    assert_eq!(
        edits
            .command(
                &state,
                true,
                "get_many",
                &json!({"paths":[a,
        ["gi","entities","3","cash"], ["mi","2"], a]})
            )
            .unwrap()
            .unwrap(),
        json!(["56.50", "55.63", "2.46", "56.50"])
    );
}

#[test]
fn batch_rollback_restores_nested_edits_and_gone() {
    let state = example();
    let mut edits = Edits::default();
    let old = edits.materialize(&state).unwrap();
    let batch = json!({"items":[
        {"path":["gov"],"value":{"a":1}},
        {"path":["gov","a"],"value":2},
        {"path":["ledger","rows",0,1,"bal",2],"value":1},
        {"path":[],"value":old}
    ]});
    let err = edits
        .command(&state, false, "set_many", &batch)
        .unwrap_err();
    assert_eq!(err["code"], "INVALID_VALUE");
    assert_eq!(err["index"], 3);
    assert_eq!(err["path"], json!([]));
    assert!(!edits.is_dirty());
    assert_eq!(edits.materialize(&state).unwrap(), old);
    edits
        .command(
            &state,
            false,
            "set_many",
            &json!({"items": &batch["items"].as_array().unwrap()[..2]}),
        )
        .unwrap();
    assert_eq!(edits.raw(&state, &[json!("gov")]).unwrap(), json!({"a":2}));
    assert!(edits
        .raw(&state, &[json!("gov"), json!("missing")])
        .is_err());
}

#[test]
fn subtree_converts_with_its_new_good_and_current_precision() {
    let state = example();
    let mut edits = Edits::default();
    let read = json!({"path":[]});
    let full = edits.command(&state, true, "get", &read).unwrap().unwrap();
    assert_eq!(full["book"]["orders"][0]["qty"], "1.00");
    assert_eq!(full["history"][0]["2"]["weighted"], "2.3616");
    assert_eq!(full["market"]["loans"]["volume"], "0.00");
    assert_eq!(full["market"]["labor"]["volume"], 0);
    edits
        .command(&state, true, "set", &json!({"path":[], "value":full}))
        .unwrap();
    assert_eq!(
        edits.materialize(&state).unwrap(),
        serde_json::to_value(&state).unwrap()
    );
    let mut order = full["book"]["orders"][0].clone();
    order["good_id"] = json!(0);
    order["price_min"] = json!("0.005");
    edits
        .command(
            &state,
            true,
            "set_many",
            &json!({"items":[
                {"path":["book","orders",0],"value":order},
                {"path":["business","definition","precision"],"value":3},
                {"path":["mi","2"],"value":"2.675"}
            ]}),
        )
        .unwrap();
    let storage = edits.materialize(&state).unwrap();
    assert_eq!(storage["book"]["orders"][0]["price_min"], 5000);
    assert_eq!(storage["mi"]["2"], 2675);
    assert_eq!(
        edits
            .command(&state, true, "get", &json!({"path":["mi","2"]}))
            .unwrap(),
        Some(json!("2.675"))
    );
}
