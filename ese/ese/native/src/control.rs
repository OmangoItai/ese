//! The frame owns the only live world. A failed tick consumes it and leaves
//! previously published checkpoints untouched.
use crate::{
    decode,
    edits::Edits,
    error,
    input::read,
    policy::{Action, Native, Signal},
    report::Reports,
    runtime::{Policy, State, TickReport},
    values::{Value, V},
    workspace::Workspace,
    world, Context, Json, Program, Res,
};
use serde_json::json;
use std::{
    cell::RefCell,
    fs,
    io::Write,
    path::{Path, PathBuf},
    rc::Rc,
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc,
    },
};
#[cfg(test)]
mod boundary_tests;
mod interactive;
use interactive::Channel;

#[derive(Default)]
pub struct Options {
    pub world: Option<PathBuf>,
    pub load: Option<PathBuf>,
    pub save: Option<PathBuf>,
    pub checkpoint: Option<PathBuf>,
    pub checkpoint_every: u32,
    pub reports: Option<bool>,
    pub hashes: Option<bool>,
    pub log: Option<PathBuf>,
    pub moves: Option<PathBuf>,
    pub default_log: Option<PathBuf>,
    pub mode: Option<bool>,
    pub actual: bool,
    pub ticks: u32,
    pub seed: u64,
    pub mi_period: Option<u32>,
    pub mi_noise: Option<String>,
    pub gi_noise: Option<String>,
    pub version: Option<String>,
    pub interrupt: bool,
    /// Requests received during business are consumed once at the next P0.
    pub interrupt_requested: Arc<AtomicBool>,
    pub control_stdin: bool,
    pub interactive: bool,
    pub confirm_large: bool,
}

impl Options {
    pub fn parse(args: impl IntoIterator<Item = String>) -> Res<Self> {
        let mut it = args.into_iter();
        let mut options = Self::default();
        while let Some(k) = it.next() {
            let mut value = || it.next().ok_or_else(|| format!("缺少 {k} 参数值"));
            let switch = |v: String| match v.as_str() {
                "on" => Ok(true),
                "off" => Ok(false),
                _ => Err(format!("{k} 需要 on 或 off")),
            };
            match k.as_str() {
                "--checkpoint" => options.checkpoint = Some(value()?.into()),
                "--checkpoint-every" => {
                    options.checkpoint_every = value()?
                        .parse()
                        .map_err(|_| "checkpoint_every 须为非负 u32")?
                }
                "--reports" => options.reports = Some(switch(value()?)?),
                "--hashes" => options.hashes = Some(switch(value()?)?),
                "--world" => options.world = Some(value()?.into()),
                "--load" => options.load = Some(value()?.into()),
                "--save" => options.save = Some(value()?.into()),
                "--log" => options.log = Some(value()?.into()),
                "--moves" => options.moves = Some(value()?.into()),
                "--default-log" => options.default_log = Some(value()?.into()),
                "--version" => options.version = Some(value()?),
                "--seed" => options.seed = value()?.parse().map_err(error)?,
                "--mi-noise" => options.mi_noise = Some(value()?),
                "--gi-noise" => options.gi_noise = Some(value()?),
                "--mi-period" => {
                    options.mi_period =
                        Some(value()?.parse().map_err(|_| "mi_period 必须是正 u32")?)
                }
                "--ticks" => options.ticks = value()?.parse().map_err(error)?,
                "--interrupt" => options.interrupt = true,
                "--control-stdin" => options.control_stdin = true,
                "--interactive" => options.interactive = true,
                "--confirm-large" => options.confirm_large = true,
                "--units" => {
                    options.actual = match value()?.as_str() {
                        "storage" => false,
                        "actual" => true,
                        _ => return Err("units 需要 storage 或 actual".into()),
                    }
                }
                "--mode" => {
                    options.mode = Some(match value()?.as_str() {
                        "allocate" => true,
                        "market" => false,
                        _ => return Err("mode 需要 market 或 allocate".into()),
                    })
                }
                _ => return Err(format!("未知参数 {k}")),
            }
        }
        if options.interactive && options.control_stdin {
            return Err("--interactive 与 --control-stdin 不能同时使用".into());
        }
        if options.load.is_some() == options.world.is_some() {
            return Err("需要且只能指定 --world 或 --load".into());
        }
        if options.mode.is_some() != options.world.is_some() {
            return Err("新建必须指定 --mode，续跑沿用存档模式".into());
        }
        if options.load.is_some()
            && (options.mi_period.is_some()
                || options.mi_noise.is_some()
                || options.gi_noise.is_some())
        {
            return Err("续跑沿用存档的统计配置".into());
        }
        Ok(options)
    }
    pub(crate) fn detailed(&self) -> bool {
        self.reports
            .unwrap_or(self.log.is_some() || cfg!(debug_assertions))
    }
    pub(crate) fn hash_enabled(&self) -> bool {
        self.hashes.unwrap_or(cfg!(debug_assertions))
    }
    fn same(a: &Path, b: &Path) -> Res<bool> {
        if a.exists() && b.exists() {
            return same_file::is_same_file(a, b).map_err(error);
        }
        let absolute = |path: &Path| -> Res<PathBuf> {
            let parent = path
                .parent()
                .filter(|p| !p.as_os_str().is_empty())
                .unwrap_or(Path::new("."));
            let path = parent
                .canonicalize()
                .map_err(error)?
                .join(path.file_name().ok_or("无效的保存路径")?);
            #[cfg(windows)]
            let path = PathBuf::from(path.to_string_lossy().to_lowercase());
            Ok(path)
        };
        Ok(absolute(a)? == absolute(b)?)
    }
    fn validate_outputs(&self) -> Res<()> {
        if self.checkpoint_every > 0 && self.checkpoint.is_none() {
            return Err("周期存档须指定 --checkpoint 路径".into());
        }
        if self.log.is_some() && !self.detailed() {
            return Err("--reports off 与 --log 冲突".into());
        }
        let mut checked: Vec<&Path> = Vec::new();
        for path in [
            &self.save,
            &self.checkpoint,
            &self.log,
            &self.moves,
            &self.default_log,
        ]
        .into_iter()
        .flatten()
        {
            self.check_path(path)?;
            for prior in &checked {
                if Self::same(path, prior)? {
                    return Err("存档与各日志必须使用不同文件".into());
                }
            }
            checked.push(path.as_path());
        }
        Ok(())
    }
    fn check_macro_target(&self, path: &Path) -> Res<()> {
        for reserved in [
            &self.save,
            &self.checkpoint,
            &self.log,
            &self.moves,
            &self.default_log,
        ]
        .into_iter()
        .flatten()
        {
            if Self::same(path, reserved)? {
                return Err("P0 另存与其他存档必须使用不同文件".into());
            }
        }
        Ok(())
    }
    pub(crate) fn check_path(&self, path: &Path) -> Res<()> {
        if path.exists() {
            for source in [&self.load, &self.world].into_iter().flatten() {
                if same_file::is_same_file(path, source).map_err(error)? {
                    return Err("不得覆盖来源世界或存档".into());
                }
            }
        }
        Ok(())
    }
    pub(crate) fn check_save(&self, path: &Path) -> Res<()> {
        self.check_path(path)?;
        if path.exists() {
            for log in [&self.log, &self.moves, &self.default_log]
                .into_iter()
                .flatten()
            {
                if same_file::is_same_file(path, log).map_err(error)? {
                    return Err("存档与日志必须使用不同文件".into());
                }
            }
        }
        Ok(())
    }
    fn write(&self, path: &Path, data: &str) -> Res<()> {
        self.check_save(path)?;
        let parent = path
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new("."));
        let mut tmp = tempfile::NamedTempFile::new_in(parent).map_err(error)?;
        tmp.write_all(data.as_bytes()).map_err(error)?;
        tmp.as_file().sync_all().map_err(error)?;
        tmp.persist(path).map_err(error)?;
        Ok(())
    }
}

struct Frame {
    state: State,
    edits: Edits,
    allocate_mode: bool,
    next_macro: usize,
    applied: Option<Signal>,
    in_control: bool,
}

impl Frame {
    fn load(o: &Options, p: &dyn Program, version: &str) -> Res<Self> {
        if let Some(path) = &o.world {
            let w = world::load_world_checked(path, |f| {
                // Mirror loader::resource::ResourceEstimate::file without linking PyO3.
                use std::mem::size_of;
                type Holding = (u32, [i64; 3]);
                let e = u128::from(f.entities);
                let h = u128::from(f.holdings);
                let bytes = u128::from(f.file_bytes);
                let base = (16 << 20)
                    + (size_of::<(Vec<Holding>, u64)>() as u128 + 384) * e
                    + 1024 * u128::from(f.goods)
                    + 4 * size_of::<Holding>() as u128 * h;
                let estimate = (base + 4 * bytes).max(base * 3 + 512 * e + 128 * h) + 32 * bytes;
                if estimate >= 1_000_000_000 && !o.confirm_large {
                    return Err(format!("RESOURCE_CONFIRMATION_REQUIRED: {estimate} bytes"));
                }
                Ok(())
            })?;
            let allocate_mode = o.mode.ok_or("缺少 --mode")?;
            let settings = (
                o.mi_period.unwrap_or(1),
                o.mi_noise.as_deref().unwrap_or("0"),
                o.gi_noise.as_deref().unwrap_or("0"),
            );
            let state = State::new_with_information(
                &w,
                o.seed,
                version.into(),
                &Native::new(p, allocate_mode),
                settings,
            )?;
            return Ok(Self {
                state,
                edits: Edits::default(),
                allocate_mode,
                next_macro: 0,
                applied: None,
                in_control: false,
            });
        }
        let text = fs::read_to_string(o.load.as_ref().ok_or("缺少 --load")?).map_err(error)?;
        let data: Json = serde_json::from_str(&text).map_err(|e| format!("存档解码失败 {e}"))?;
        if !data.is_object() {
            return Err("存档根节点必须是对象".into());
        }
        let paused = data.get("control_tick").is_some();
        let state = if paused { &data["state"] } else { &data };
        let allocate_mode = match state["mode"].as_str() {
            Some("market") => false,
            Some("allocate") => true,
            _ => return Err("存档 mode 须为 market 或 allocate".into()),
        };
        let policy = Native::new(p, allocate_mode);
        let restored = if paused {
            State::restore_control(&state.to_string(), version, &policy)?
        } else {
            State::restore(&text, version, &policy)?
        };
        let mut result = Self {
            state: restored,
            edits: Edits::default(),
            allocate_mode,
            next_macro: 0,
            applied: None,
            in_control: false,
        };
        if paused {
            if data["control_tick"] != result.state.tick()
                || data["completed_tick"] != result.state.tick() - 1
            {
                return Err("P0 存档轮次不一致".into());
            }
            result.next_macro = decode(data["next_macro"].clone())?;
            result.applied = decode(
                data.get("applied_switch")
                    .ok_or("缺少已处理的切换信号")?
                    .clone(),
            )?;
            // Older control files also contain a rollback copy. It is neither
            // needed nor authoritative for resuming this position.
            if result.state.pending_switch().is_some()
                || result.applied.is_some_and(|s| s.0 != result.allocate_mode)
            {
                return Err("P0 切换与当前模式不一致".into());
            }
            result.in_control = true;
        }
        Ok(result)
    }
    fn snapshot(&self) -> Res<String> {
        if self.in_control {
            return Ok(
                json!({"completed_tick":self.state.tick()-1,"control_tick":self.state.tick(),
                "next_macro":self.next_macro,"applied_switch":self.applied,
                "state":self.edits.materialize(&self.state)?})
                .to_string(),
            );
        }
        self.state.snapshot()
    }
    fn switch(&mut self, p: &dyn Program, version: &str, signal: Signal) -> Res<()> {
        if self.applied.is_some_and(|s| s != signal) {
            return Err("同轮切换冲突".into());
        }
        if self.allocate_mode != signal.0 {
            self.edits.before_switch(&self.state)?;
            self.state.mount(
                &Native::new(p, self.allocate_mode),
                &Native::new(p, signal.0),
                version.into(),
                true,
                Some(signal.1),
            )?;
            self.allocate_mode = signal.0;
            self.edits.switched(&self.state, signal.1)?;
        }
        self.applied = Some(signal);
        Ok(())
    }
    fn validate(&mut self, p: &dyn Program) -> Res<()> {
        if !self.edits.is_dirty() {
            return self.state.verify();
        }
        let data = self.edits.materialize(&self.state)?;
        if data["tick"] != self.state.tick() {
            return Err("state.tick 与暂停位置不一致".into());
        }
        let mode = if self.allocate_mode {
            "allocate"
        } else {
            "market"
        };
        if data["mode"] != mode {
            return Err("state.mode 与生效模式不一致".into());
        }
        // Only the candidate acquires rebuilt indexes. On error the original
        // state, edited fields, and macro cursor all remain usable.
        let candidate = State::edited(&data.to_string(), &Native::new(p, self.allocate_mode))?;
        self.state = candidate;
        self.edits = Edits::default();
        Ok(())
    }

    fn dispatch(
        mut self,
        p: &dyn Program,
        version: &str,
        o: &Options,
        kind: &'static str,
        name: &str,
    ) -> Res<(Self, Action)> {
        let mut policy = Native::new(p, self.allocate_mode);
        policy.actual = o.actual;
        policy.pending = std::sync::Mutex::new(self.applied);
        let mut ctx = Context::new(&policy, kind);
        ctx.control_version = Some(version);
        // Move the workspace only for the call. The strategy's subviews hold
        // weak references, not clones of the simulated world.
        let world = Rc::new(RefCell::new(Workspace {
            state: self.state,
            edits: self.edits,
        }));
        ctx.working = Some(world.clone());
        let result = p.invoke(&mut ctx, name, vec![])?;
        let action = if kind == "condition" {
            if read::<bool>(&result).map_err(|_| "宏条件须返回布尔值")? {
                Action::Continue
            } else {
                Action::Skip
            }
        } else {
            ctx.action.unwrap_or(Action::Pause)
        };
        let saves = std::mem::take(&mut ctx.saves);
        drop(ctx);
        let work = Rc::try_unwrap(world)
            .map_err(|_| "宏未归还工作状态")?
            .into_inner();
        self.state = work.state;
        self.edits = work.edits;
        self.allocate_mode = self.state.is_allocate();
        self.applied = *policy.pending.lock().map_err(error)?;
        for path in saves {
            let target = Path::new(&path);
            o.check_macro_target(target)?;
            o.write(target, &self.snapshot()?)?;
        }
        Ok((self, action))
    }

    fn control(
        mut self,
        p: &dyn Program,
        version: &str,
        o: &Options,
        manual: bool,
        channel: Option<&Channel>,
    ) -> Res<(Self, Option<&'static str>)> {
        if !self.in_control {
            self.in_control = true;
            if let Some(signal) = self.state.pending_switch() {
                self.state.set_pending_switch(None);
                self.switch(p, version, signal)?;
            }
        }
        if let Some(c) = channel {
            if c.boundary(&mut self, p, version, o, manual)? {
                return Ok((self, Some("terminated")));
            }
        } else if manual {
            return Ok((self, Some("paused")));
        }
        while let Some(&(kind, when, body)) = p.macros().get(self.next_macro) {
            if stopping(channel)? {
                return Ok((self, Some("terminated")));
            }
            self.next_macro += 1;
            let (frame, condition) = self.dispatch(p, version, o, "condition", when)?;
            self = frame;
            if condition == Action::Skip {
                continue;
            }
            let (frame, action) = self.dispatch(p, version, o, kind, body)?;
            self = frame;
            if action == Action::Stop || stopping(channel)? {
                return Ok((self, Some("terminated")));
            }
            if action == Action::Pause {
                let Some(c) = channel else {
                    return Ok((self, Some("paused")));
                };
                if c.boundary(&mut self, p, version, o, true)? {
                    return Ok((self, Some("terminated")));
                }
            } else if self.edits.is_dirty() {
                self.validate(p)?;
            }
        }
        if stopping(channel)? {
            return Ok((self, Some("terminated")));
        }
        if self.edits.is_dirty() {
            self.validate(p)?
        }
        self.next_macro = 0;
        self.applied = None;
        self.in_control = false;
        Ok((self, None))
    }
}

fn stopping(channel: Option<&Channel>) -> Res<bool> {
    channel.map_or(Ok(false), Channel::stopping)
}

pub fn run(program: &dyn Program, options: Options) -> Res<Json> {
    options.validate_outputs()?;
    let version = options.version.as_deref().unwrap_or("1");
    let frame = Frame::load(&options, program, version)?;
    let reports = Reports::new(program, &options, &frame.state)?;
    if options.interactive {
        interactive::listen(frame.state.tick() - 1, |channel| {
            simulate(program, &options, version, frame, reports, Some(channel))
        })
    } else {
        simulate(program, &options, version, frame, reports, None)
    }
}

fn simulate(
    program: &dyn Program,
    options: &Options,
    version: &str,
    mut frame: Frame,
    mut reports: Reports,
    channel: Option<&Channel>,
) -> Res<Json> {
    let mut status = "completed";
    let mut constants =
        crate::actual::Constants::new(program, options.actual, frame.state.precisions());
    for i in 0..options.ticks {
        let tick = frame.state.tick();
        let requested = options.interrupt_requested.swap(false, Ordering::Relaxed);
        let manual = requested || (i == 0 && options.interrupt);
        let (next, stop) = frame
            .control(program, version, options, manual, channel)
            .map_err(|e| {
                if e.starts_with("CONTROL_IO ") {
                    e
                } else {
                    format!("tick={tick} P0: {e}")
                }
            })?;
        frame = next;
        if let Some(stop) = stop {
            status = stop;
            break;
        }
        let mut policy = Native::new(program, frame.allocate_mode);
        policy.actual = options.actual;
        // Only a validated P0 edit can change these. Share immutable slots
        // among this tick's workers, never between simulation instances.
        if constants.precision != frame.state.precisions() {
            constants =
                crate::actual::Constants::new(program, options.actual, frame.state.precisions());
        }
        policy.constants = Some(&constants);
        policy.bind(&frame.state);
        frame.state.set_output(
            options.detailed(),
            options.moves.is_some() || options.detailed(),
        );
        let (state, report) = frame
            .state
            .advance(&policy)
            .map_err(|e| format!("tick={tick} {}: {e}", policy.stage()))?;
        frame.state = state;
        reports
            .record(program, &frame.state, report)
            .map_err(|e| format!("tick={tick} 轮末输出: {e}"))?;
        if options.checkpoint_every != 0 && tick % options.checkpoint_every == 0 {
            let target = options.checkpoint.as_deref().ok_or("缺少周期存档路径")?;
            frame
                .snapshot()
                .and_then(|s| options.write(target, &s))
                .map_err(|e| format!("tick={tick} 周期存档: {e}"))?;
        }
        if let Some(c) = channel {
            c.committed(tick)?;
        }
    }
    let finish = |stopped: bool| {
        let result = reports.finish(
            &frame.state,
            if stopped { "terminated" } else { status },
            frame.allocate_mode,
        )?;
        if let Some(path) = &options.save {
            options.write(path, &frame.snapshot()?)?;
        }
        Ok(result)
    };
    match channel {
        Some(c) => c.finish(finish),
        None => finish(false),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Requests(Arc<AtomicBool>);

    impl Program for Requests {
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
            &[("interrupt", "at_eleven", "pause")]
        }
        fn invoke(&self, ctx: &mut Context<'_>, name: &str, _: Vec<Value>) -> V {
            let tick = ctx.call("kernel.tick", &[], &Default::default())?;
            match name {
                "market" => Ok(Value::Tuple(vec![Value::Tuple(vec![]); 3])),
                "allocate" => Ok(Value::Int(1)),
                "regulate" => {
                    if tick == Value::Int(10) {
                        // Two requests during business, before the next P0.
                        self.0.store(true, Ordering::Relaxed);
                        self.0.store(true, Ordering::Relaxed);
                        let mode = ctx.call("kernel.mode", &[], &Default::default())?;
                        let target = if mode == Value::str("market") {
                            "allocate"
                        } else {
                            "market"
                        };
                        ctx.call(
                            "kernel.switch",
                            &[Value::str(target), Value::str("keep")],
                            &Default::default(),
                        )?;
                    }
                    Ok(Value::View(
                        vec![(
                            Value::str("tax_ratio"),
                            Value::Tuple(vec![Value::Int(0), Value::Int(1)]),
                        )]
                        .into(),
                    ))
                }
                "at_eleven" => Ok(Value::Bool(tick == Value::Int(11))),
                "pause" => Ok(Value::None),
                _ => Err(name.into()),
            }
        }
    }

    #[test]
    fn switch_then_manual_pause_then_conditional_breakpoint() {
        let tmp = tempfile::tempdir().unwrap();
        let path = tmp.path().join("initial");
        let mut world = crate::World::new(3);
        world.configure(crate::tests::definition()).unwrap();
        fs::write(&path, crate::encode_world(&world).unwrap()).unwrap();
        for allocate_mode in [false, true] {
            let mut options = Options {
                world: Some(path.clone()),
                mode: Some(allocate_mode),
                ticks: 11,
                ..Default::default()
            };
            let program = Requests(options.interrupt_requested.clone());
            for cursor in 0..=1 {
                let save = tmp.path().join(format!("pause-{allocate_mode}-{cursor}"));
                options.save = Some(save.clone());
                let result = run(&program, options).unwrap();
                assert_eq!(result["status"], "paused");
                assert_eq!(result["tick"], 11);
                let checkpoint: Json = serde_json::from_slice(&fs::read(&save).unwrap()).unwrap();
                assert_eq!(checkpoint["next_macro"], cursor);
                let expected = if allocate_mode { "market" } else { "allocate" };
                assert_eq!(checkpoint["state"]["mode"], expected);
                assert_eq!(result["mode"], expected);
                assert!(!program.0.load(Ordering::Relaxed));
                options = Options {
                    load: Some(save),
                    ticks: 1,
                    interrupt_requested: program.0.clone(),
                    ..Default::default()
                };
            }
            let result = run(&program, options).unwrap();
            assert_eq!(result["status"], "completed");
            assert_eq!(result["tick"], 12);
        }
    }
}
