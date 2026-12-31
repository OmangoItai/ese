//! RC1a/f. Coordinate the controller and the business callback explicitly.
use super::*;
use std::sync::{
    mpsc::{self, Receiver, Sender},
    Mutex,
};
use std::time::Duration;

const TIMEOUT: Duration = Duration::from_secs(15);

struct Callback {
    entered: Sender<()>,
    release: Mutex<Receiver<()>>,
    calls: Mutex<Vec<String>>,
}
impl Program for Callback {
    fn entries(&self) -> &'static [&'static str] {
        &["market", "allocate", "regulate"]
    }
    fn decisions(&self) -> &'static [crate::Rule] {
        &[]
    }
    fn priority(&self) -> &'static [(u32, u64)] {
        &[]
    }
    fn macros(&self) -> &'static [crate::Macro] {
        &[
            ("interrupt", "eleven", "first"),
            ("interrupt", "eleven", "second"),
            ("interrupt", "eleven", "third"),
        ]
    }
    fn invoke(&self, ctx: &mut Context<'_>, name: &str, _: Vec<Value>) -> V {
        let tick = ctx.call("kernel.tick", &[], &vec![])?;
        match name {
            "market" => Ok(Value::Tuple(vec![Value::Tuple(vec![]); 3])),
            "allocate" => Ok(Value::Int(1)),
            "regulate" => {
                if tick == Value::Int(10) {
                    ctx.call(
                        "kernel.switch",
                        &[Value::str("allocate"), Value::str("keep")],
                        &vec![],
                    )?;
                    self.entered.send(()).unwrap();
                    self.release.lock().unwrap().recv_timeout(TIMEOUT).unwrap();
                }
                Ok(Value::map(vec![(
                    Value::str("tax_ratio"),
                    Value::Tuple(vec![Value::Int(0), Value::Int(1)]),
                )]))
            }
            "eleven" => Ok(Value::Bool(tick == Value::Int(11))),
            "first" | "second" | "third" => {
                self.calls.lock().unwrap().push(name.into());
                ctx.call(
                    if name == "second" {
                        "kernel.pause"
                    } else {
                        "kernel.run"
                    },
                    &[],
                    &vec![],
                )
            }
            _ => Err(name.into()),
        }
    }
}
struct Out(Vec<u8>, Sender<Json>);
impl Write for Out {
    fn write(&mut self, data: &[u8]) -> std::io::Result<usize> {
        self.0.extend_from_slice(data);
        Ok(data.len())
    }
    fn flush(&mut self) -> std::io::Result<()> {
        let record = serde_json::from_slice(&self.0).unwrap();
        self.0.clear();
        self.1.send(record).unwrap();
        Ok(())
    }
}

#[test]
fn request_during_ten_pauses_after_switch_or_stops_before_macros() {
    let folder = tempfile::tempdir().unwrap();
    let path = folder.path().join("world");
    let mut world = crate::World::new(3);
    world.configure(crate::tests::definition()).unwrap();
    fs::write(&path, crate::encode_world(&world).unwrap()).unwrap();
    for stop in [false, true] {
        let (entered, ready) = mpsc::channel();
        let (release, hold) = mpsc::channel();
        let program = Callback {
            entered,
            release: Mutex::new(hold),
            calls: Mutex::new(vec![]),
        };
        let (out, events) = mpsc::channel();
        let channel = Channel::new(0, Out(vec![], out));
        let options = Options {
            world: Some(path.clone()),
            mode: Some(false),
            ticks: 20,
            seed: 42,
            interactive: true,
            ..Default::default()
        };
        let frame = Frame::load(&options, &program, "1").unwrap();
        let reports = Reports::new(&program, &options, &frame.state).unwrap();
        let host = &channel;
        std::thread::scope(|scope| {
            let driver = scope.spawn(move || {
                let next = || events.recv_timeout(TIMEOUT).unwrap();
                let command = |cmd: &str| {
                    let mut request = json!({"id":42,"cmd":cmd});
                    if cmd == "get" {
                        request["path"] = json!(["mode"])
                    }
                    host.receive(request.to_string().as_bytes()).unwrap();
                    let reply = next();
                    assert_eq!(reply["id"], 42);
                    reply
                };
                ready.recv_timeout(TIMEOUT).unwrap();
                assert_eq!(command("pause")["ok"], true);
                assert_eq!(command("pause")["ok"], true);
                let status = command("status");
                assert_eq!(status["value"]["status"], "pause_requested");
                assert_eq!(status["value"]["completed_tick"], 9);
                assert_eq!(command("get")["error"]["code"], "INVALID_STATE");
                if stop {
                    assert_eq!(command("stop")["ok"], true);
                }
                release.send(()).unwrap();
                if !stop {
                    let mut expected = json!({
                        "event": "paused", "completed_tick": 10,
                        "control_tick": 11, "next_macro": 0
                    });
                    assert_eq!(next(), expected);
                    assert_eq!(command("get")["value"], "allocate");
                    assert_eq!(command("resume")["ok"], true);
                    expected["next_macro"] = json!(2);
                    assert_eq!(next(), expected);
                    assert_eq!(command("resume")["ok"], true);
                }
                let result = next();
                assert_eq!(result["event"], "result");
                assert_eq!(result["result"]["ticks"], if stop { 10 } else { 20 });
                let expected_status = if stop { "terminated" } else { "completed" };
                assert_eq!(result["result"]["status"], expected_status);
            });
            simulate(&program, &options, "1", frame, reports, Some(host)).unwrap();
            driver.join().unwrap();
        });
        let calls = program.calls.into_inner().unwrap();
        if stop {
            assert!(calls.is_empty())
        } else {
            assert_eq!(calls, ["first", "second", "third"])
        }
    }
}
