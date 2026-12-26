//! P0 and command-line driver. The committed state stays untouched until
//! every worker and the kernel's own end-of-tick validation have completed.
use crate::{
    decode, error,
    policy::{Native, Signal},
    report::Reports,
    runtime::{Policy, State, TickReport},
    world, Context, Json, Program, Res,
};
use serde_json::json;
use std::{
    fs,
    io::Write,
    path::{Path, PathBuf},
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc,
    },
};

#[derive(Default)]
pub struct Options {
    pub world: Option<PathBuf>,
    pub load: Option<PathBuf>,
    pub save: Option<PathBuf>,
    pub log: Option<PathBuf>,
    pub moves: Option<PathBuf>,
    pub default_log: Option<PathBuf>,
    pub mode: Option<bool>,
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
    pub confirm_large: bool,
}

impl Options {
    pub fn parse(args: impl IntoIterator<Item = String>) -> Res<Self> {
        let mut it = args.into_iter();
        let mut options = Self::default();
        while let Some(k) = it.next() {
            let mut value = || it.next().ok_or_else(|| format!("缺少 {k} 参数值"));
            match k.as_str() {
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
                "--confirm-large" => options.confirm_large = true,
                "--mode" => {
                    options.mode = Some(match value()?.as_str() {
                        "central" => true,
                        "market" => false,
                        _ => return Err("mode 需要 central 或 market".into()),
                    })
                }
                _ => return Err(format!("未知参数 {k}")),
            }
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
    central: bool,
    next_macro: usize,
    applied: Option<Signal>,
    before: Option<State>,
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
            let central = o.mode.ok_or("缺少 --mode")?;
            let settings = (
                o.mi_period.unwrap_or(1),
                o.mi_noise.as_deref().unwrap_or("0"),
                o.gi_noise.as_deref().unwrap_or("0"),
            );
            let state = State::new_with_information(
                &w,
                o.seed,
                version.into(),
                &Native::new(p, central),
                settings,
            )?;
            return Ok(Self {
                state,
                central,
                next_macro: 0,
                applied: None,
                before: None,
            });
        }
        let text = fs::read_to_string(o.load.as_ref().ok_or("缺少 --load")?).map_err(error)?;
        let data: Json = serde_json::from_str(&text).map_err(|e| format!("存档解码失败 {e}"))?;
        if !data.is_object() {
            return Err("存档根节点必须是对象".into());
        }
        let paused = data.get("control_tick").is_some();
        let state = if paused { &data["state"] } else { &data };
        let central = decode(state["custom"].clone())?;
        let policy = Native::new(p, central);
        let restored = if paused {
            State::restore_control(&state.to_string(), version, &policy)?
        } else {
            State::restore(&text, version, &policy)?
        };
        let mut result = Self {
            state: restored,
            central,
            next_macro: 0,
            applied: None,
            before: None,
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
            let before = &data["before"];
            let before_policy = Native::new(p, decode(before["custom"].clone())?);
            let prior = State::restore_before(&before.to_string(), version, &before_policy)?;
            if prior.tick() != result.state.tick() {
                return Err("P0 回滚状态轮次不一致".into());
            }
            if result.state.pending_switch().is_some()
                || prior
                    .pending_switch()
                    .is_some_and(|s| Some(s) != result.applied)
                || result.applied.map_or(prior.is_central(), |s| s.0) != result.central
            {
                return Err("P0 切换与当前模式不一致".into());
            }
            result.before = Some(prior);
        }
        Ok(result)
    }
    fn snapshot(&self) -> Res<String> {
        if let Some(before) = &self.before {
            return Ok(json!({"completed_tick":self.state.tick()-1,"control_tick":self.state.tick(),
                "next_macro":self.next_macro,"applied_switch":self.applied,"state":self.state,"before":before}).to_string());
        }
        self.state.snapshot()
    }
    fn switch(&mut self, p: &dyn Program, version: &str, signal: Signal) -> Res<()> {
        if self.applied.is_some_and(|s| s != signal) {
            return Err("同轮切换冲突".into());
        }
        if self.central != signal.0 {
            self.state.mount(
                &Native::new(p, self.central),
                &Native::new(p, signal.0),
                version.into(),
                true,
                Some(signal.1),
            )?;
            self.central = signal.0;
        }
        self.applied = Some(signal);
        Ok(())
    }
    fn dispatch(
        &mut self,
        p: &dyn Program,
        version: &str,
        o: &Options,
        kind: &'static str,
        name: &str,
    ) -> Res<Json> {
        let mut policy = Native::new(p, self.central);
        policy.current = Some(&self.state);
        policy.pending = std::sync::Mutex::new(self.applied);
        let mut ctx = Context::new(&policy, kind);
        ctx.control_version = Some(version);
        let result = p.invoke(&mut ctx, name, vec![])?;
        let signal = *policy.pending.lock().map_err(error)?;
        let Context {
            edited,
            switched,
            resume,
            saves,
            ..
        } = ctx;
        if let Some(working) = switched {
            self.state = *working;
            self.central = self.state.is_central();
        }
        if let Some(state) = edited {
            self.state = State::edited(&state.to_string(), &Native::new(p, self.central))?;
        }
        self.applied = signal;
        for path in saves {
            o.write(Path::new(&path), &self.snapshot()?)?;
        }
        Ok(if kind == "condition" {
            result
        } else {
            json!(resume)
        })
    }
    fn step(&mut self, p: &dyn Program, version: &str, o: &Options, manual: bool) -> Res<Step> {
        let has_control = manual || !p.macros().is_empty() || self.state.pending_switch().is_some();
        if self.before.is_none() && has_control {
            // Clone the kernel's copy-on-write schedule. Serialize it only when
            // a control actually requests a checkpoint.
            self.before = Some(self.state.clone());
            if let Some(signal) = self.state.pending_switch() {
                self.state.set_pending_switch(None);
                self.switch(p, version, signal)?;
            }
        }
        if manual {
            return Ok(Step::Stop("paused"));
        }
        while let Some(&(kind, when, body)) = p.macros().get(self.next_macro) {
            self.next_macro += 1;
            let hit = self.dispatch(p, version, o, "condition", when)?;
            if !hit.as_bool().ok_or("宏条件须返回布尔值")? {
                continue;
            }
            let resume = self.dispatch(p, version, o, kind, body)?;
            if kind == "terminate" {
                return Ok(Step::Stop("terminated"));
            }
            if resume != true {
                return Ok(Step::Stop("paused"));
            }
        }
        let mut policy = Native::new(p, self.central);
        policy.current = Some(&self.state);
        let (state, report) = self.state.clone().advance(&policy)?;
        self.state = state;
        self.next_macro = 0;
        self.applied = None;
        self.before = None;
        Ok(Step::Report(report))
    }
}

enum Step {
    Stop(&'static str),
    Report(TickReport),
}

pub fn run(program: &dyn Program, options: Options) -> Res<Json> {
    let version = options.version.as_deref().unwrap_or("1");
    let mut frame = Frame::load(&options, program, version)?;
    let mut status = "completed";
    let mut reports = Reports::new(program, &options, &frame.state)?;
    for i in 0..options.ticks {
        let requested = options.interrupt_requested.swap(false, Ordering::Relaxed);
        let manual = requested || (i == 0 && options.interrupt);
        match frame.step(program, version, &options, manual)? {
            Step::Report(r) => reports.record(program, &frame.state, r)?,
            Step::Stop(s) => {
                status = s;
                break;
            }
        }
    }
    // An uncommitted P0 edit belongs to its checkpoint, not the last completed tick.
    let committed = frame.before.as_ref().unwrap_or(&frame.state);
    let result = reports.finish(committed, status, frame.central)?;
    if let Some(path) = &options.save {
        options.write(path, &frame.snapshot()?)?;
    }
    Ok(result)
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
        fn invoke(&self, ctx: &mut Context<'_>, name: &str, _: Vec<Json>) -> Res<Json> {
            let tick = ctx.call("kernel.tick", &[], &Default::default())?;
            match name {
                "market" => Ok(json!([[], [], []])),
                "allocate" => Ok(json!(1)),
                "regulate" => {
                    if tick == 10 {
                        // Two requests during business, before the next P0.
                        self.0.store(true, Ordering::Relaxed);
                        self.0.store(true, Ordering::Relaxed);
                        let mode = ctx.call("kernel.mode", &[], &Default::default())?;
                        let target = if mode == "market" {
                            "central"
                        } else {
                            "market"
                        };
                        ctx.call(
                            "kernel.switch",
                            &[json!(target), json!("keep")],
                            &Default::default(),
                        )?;
                    }
                    Ok(json!({"tax_ratio":[0,1]}))
                }
                "at_eleven" => Ok(json!(tick == 11)),
                "pause" => Ok(Json::Null),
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
        for central in [false, true] {
            let mut options = Options {
                world: Some(path.clone()),
                mode: Some(central),
                ticks: 11,
                ..Default::default()
            };
            let program = Requests(options.interrupt_requested.clone());
            for cursor in 0..=1 {
                let save = tmp.path().join(format!("pause-{central}-{cursor}"));
                options.save = Some(save.clone());
                let result = run(&program, options).unwrap();
                assert_eq!(result["status"], "paused");
                assert_eq!(result["tick"], 11);
                let checkpoint: Json = serde_json::from_slice(&fs::read(&save).unwrap()).unwrap();
                assert_eq!(checkpoint["next_macro"], cursor);
                assert_eq!(checkpoint["state"]["custom"], !central);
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
