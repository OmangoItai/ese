//! The input thread owns no world. Only the simulation thread can service
//! stateful requests. The gate serializes replies, events and phase changes.
use super::{Frame, Json, Options, Program, Res};
use serde_json::json;
use std::{
    io::{self, Read, Write},
    path::Path,
    sync::{Arc, Condvar, Mutex, MutexGuard},
    thread,
};

mod protocol;
mod shutdown;

struct Gate {
    status: &'static str,
    completed: u32,
    cursor: usize,
    step: bool,
    request: Option<Json>,
    failure: Option<String>,
    closed: bool,
    output: Box<dyn Write + Send>,
}

impl Gate {
    fn ready(&self) -> Res<()> {
        match &self.failure {
            Some(reason) => Err(reason.clone()),
            None => Ok(()),
        }
    }

    fn write(&mut self, message: &Json) -> Res<()> {
        serde_json::to_writer(&mut self.output, message)
            .map_err(|e| format!("CONTROL_IO write: {e}"))?;
        self.output
            .write_all(b"\n")
            .map_err(|e| format!("CONTROL_IO write: {e}"))?;
        self.output
            .flush()
            .map_err(|e| format!("CONTROL_IO flush: {e}"))
    }

    fn respond(&mut self, id: &Json, result: Result<Option<Json>, Json>) -> Res<()> {
        let mut response = json!({"id":id,"ok":result.is_ok()});
        match result {
            Ok(Some(value)) => response["value"] = value,
            Ok(None) => {}
            Err(error) => response["error"] = error,
        }
        self.write(&response)
    }

    fn reject(&mut self, id: &Json, code: &str, reason: &str) -> Res<()> {
        self.respond(
            id,
            Err(json!({"code":code,"message":reason,"tick":self.completed+1})),
        )
    }

    fn status(&self) -> Json {
        let paused = self.status == "paused";
        json!({"status":self.status,"completed_tick":self.completed,
               "control_tick":paused.then(||self.completed+1),
               "next_macro":paused.then_some(self.cursor)})
    }
}

pub(super) struct Channel {
    gate: Mutex<Gate>,
    signal: Condvar,
}

impl Channel {
    pub(super) fn new(completed: u32, output: impl Write + Send + 'static) -> Self {
        Self {
            gate: Mutex::new(Gate {
                status: "running",
                completed,
                cursor: 0,
                step: false,
                request: None,
                failure: None,
                closed: false,
                output: Box::new(output),
            }),
            signal: Condvar::new(),
        }
    }

    fn lock(&self) -> MutexGuard<'_, Gate> {
        self.gate.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn wait<'a>(&self, gate: MutexGuard<'a, Gate>) -> MutexGuard<'a, Gate> {
        self.signal.wait(gate).unwrap_or_else(|e| e.into_inner())
    }

    // Running requests (including acknowledgements) are independent of the
    // duration of a tick. At most one command needs to cross into the frame.
    pub(super) fn receive(&self, line: &[u8]) -> Res<()> {
        let command = protocol::parse(line);
        let mut gate = self.lock();
        if gate.closed {
            return Ok(());
        }
        let request = match command {
            Ok(cmd) => cmd,
            Err((id, why)) => return gate.reject(&id, "INVALID_COMMAND", why),
        };
        let id = &request["id"];
        let cmd = request["cmd"].as_str().unwrap();
        match cmd {
            "status" => {
                let value = gate.status();
                gate.respond(id, Ok(Some(value)))
            }
            "stop" => {
                gate.status = "stop_requested";
                gate.respond(id, Ok(None))?;
                self.signal.notify_all();
                Ok(())
            }
            "pause" if gate.status != "stop_requested" => {
                if gate.status == "running" {
                    gate.status = "pause_requested"
                }
                gate.respond(id, Ok(None))
            }
            _ if gate.status != "paused" => {
                gate.reject(id, "INVALID_STATE", "此命令只能在停稳后执行")
            }
            _ => {
                gate.request = Some(request);
                self.signal.notify_all();
                while !gate.closed && gate.request.is_some() {
                    gate = self.wait(gate);
                }
                Ok(())
            }
        }
    }

    pub(super) fn stopping(&self) -> Res<bool> {
        let gate = self.lock();
        gate.ready()?;
        Ok(gate.status == "stop_requested")
    }

    pub(super) fn committed(&self, tick: u32) -> Res<()> {
        let mut gate = self.lock();
        gate.ready()?;
        gate.completed = tick;
        if gate.step && gate.status == "running" {
            gate.status = "pause_requested"
        }
        gate.step = false;
        Ok(())
    }

    pub(super) fn boundary(
        &self,
        frame: &mut Frame,
        p: &dyn Program,
        version: &str,
        o: &Options,
        forced: bool,
    ) -> Res<bool> {
        let mut gate = self.lock();
        gate.ready()?;
        if gate.status == "stop_requested" {
            return Ok(true);
        }
        if !forced && gate.status != "pause_requested" {
            return Ok(false);
        }
        gate.status = "paused";
        gate.cursor = frame.next_macro;
        gate.step = false;
        let mut event = gate.status();
        event.as_object_mut().unwrap().remove("status");
        event["event"] = json!("paused");
        gate.write(&event)?;
        loop {
            gate.ready()?;
            if gate.status == "stop_requested" {
                return Ok(true);
            }
            let Some(request) = gate.request.take() else {
                gate = self.wait(gate);
                continue;
            };
            let cmd = request["cmd"].as_str().unwrap();
            let response = match cmd {
                "get" | "set" | "get_many" | "set_many" => {
                    frame.edits.command(&frame.state, o.actual, cmd, &request)
                }
                "save" => {
                    let path = Path::new(request["path"].as_str().unwrap());
                    o.check_macro_target(path)
                        .and_then(|_| o.write(path, &frame.snapshot()?))
                        .map(|_| None)
                        .map_err(
                            |e| json!({"code":"SAVE_FAILED","message":e,"tick":frame.state.tick()}),
                        )
                }
                "switch" => {
                    frame.switch(
                        p,
                        version,
                        (
                            request["mode"] == "allocate",
                            request["pending"] == "cancel",
                        ),
                    )?;
                    Ok(None)
                }
                "step" | "resume" => frame.validate(p).map(|_| None).map_err(|e| {
                    protocol::validation(frame.state.tick(), e, frame.edits.error_path())
                }),
                _ => unreachable!("command already validated"),
            };
            let wake = response.is_ok() && matches!(cmd, "step" | "resume");
            gate.respond(&request["id"], response)?;
            self.signal.notify_all();
            if wake {
                gate.step = cmd == "step";
                gate.status = "running";
                return Ok(false);
            }
        }
    }

    pub(super) fn finish(&self, finish: impl FnOnce(bool) -> Res<Json>) -> Res<Json> {
        let mut gate = self.lock();
        gate.ready()?;
        let result = finish(gate.status == "stop_requested")?;
        let mut event = json!({"event":"result"});
        event["result"] = result;
        gate.write(&event)?;
        gate.closed = true;
        self.signal.notify_all();
        Ok(Json::Null)
    }

    fn read(&self, mut input: impl Read) -> Res<()> {
        let mut buffer = [0u8; 16384];
        let mut line = Vec::new();
        while !self.lock().closed {
            let n = input
                .read(&mut buffer)
                .map_err(|e| format!("CONTROL_IO read: {e}"))?;
            if n == 0 {
                return Err("CONTROL_IO read: unexpected EOF".into());
            }
            for part in buffer[..n].split_inclusive(|&b| b == b'\n') {
                line.extend_from_slice(part);
                if part.last() == Some(&b'\n') {
                    self.receive(&line)?;
                    line.clear();
                }
            }
        }
        Ok(())
    }
}

pub(super) fn listen(completed: u32, run: impl FnOnce(&Channel) -> Res<Json>) -> Res<Json> {
    let channel = Arc::new(Channel::new(completed, io::BufWriter::new(io::stdout())));
    let reader = channel.clone();
    let (input, wake) = shutdown::open().map_err(|e| format!("CONTROL_IO open: {e}"))?;
    let listener = thread::Builder::new()
        .name("ese-input".into())
        .spawn(move || {
            if let Err(reason) = reader.read(input) {
                let mut gate = reader.lock();
                if !gate.closed {
                    gate.failure = Some(reason);
                    reader.signal.notify_all();
                }
            }
        })
        .map_err(|e| format!("CONTROL_IO listen: {e}"))?;
    let result = run(&channel);
    channel.lock().closed = true;
    channel.signal.notify_all();
    // An external caller may retain stdin until after the result process exits.
    // Never require the caller to close its end to let the listener exit.
    wake.close(listener)?;
    result
}
