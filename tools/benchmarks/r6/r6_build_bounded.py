"""用第 2 场原版内核隔离构建定轮 Rust 宿主。仅在副本的 main.rs 增加轮数终点。"""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter_ns
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[3]
ORIGINAL = ROOT / "reports/r6-1/rust/500000/start.json"
ARCHIVE = ROOT / "build/r6-p32/before.zip"
BUILD = ROOT / "build/r6-bounded"
KERNEL = BUILD / "kernel"
NATIVE = KERNEL / "target/release/examples/r6.exe"
HOST = "ese/kernel/examples/r6/main.rs"


def bounded(source):
    def change(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(f"原版宿主入口不符 {old}")
        source = source.replace(old, new)

    change("fn run(log: &mut Recorder, n: u32)", "fn run(log: &mut Recorder, n: u32, target: Option<u32>)")
    change("        if let Some(reason) = log.stop()? {", """        let stop = if target == Some(state.tick() - 1) {
            Some("target")
        } else {
            log.stop()?
        };
        if let Some(reason) = stop {""")
    change("    let smoke = match args.next() {", """    let mut args = args.peekable();
    let smoke = args.peek().is_some_and(|s| s == "--smoke");
    if smoke {
        args.next();
        if !args.next().is_some_and(|s| s == "3") {
            return Err("invalid smoke length".into());
        }
    }
    let target = match args.next() {""")
    change('''        None => false,
        Some(s)
            if s == "--smoke" && args.next().is_some_and(|x| x == "3") && args.next().is_none() =>
        {
            true
        }''', '''        None => None,
        Some(s) if s == "--ticks" => {
            let count = args.next().and_then(|s| s.to_string_lossy().parse::<u32>().ok())
                .ok_or("missing or invalid --ticks")?;
            if count == 0 || count == u32::MAX || (smoke && count > 3) || args.next().is_some() {
                return Err("invalid tick limit".into());
            }
            Some(count)
        }''')
    change("match run(&mut log, n)", "match run(&mut log, n, target)")
    return source


def snapshot(sources):
    return sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest()


def main():
    if sys.platform != "win32":
        raise SystemExit("R6.1 监护与采样需要 Windows")
    original = json.loads(ORIGINAL.read_bytes())["build"]
    if original["profile"] != "release" or snapshot(original["sources"]) != original["snapshot"]:
        raise ValueError("第 2 场构建记录不完整")
    sources = {}
    with ZipFile(ARCHIVE) as archive:
        for name, expected in original["sources"].items():
            if not name.startswith("ese/kernel/"):
                continue
            dest = (BUILD / Path(name).relative_to("ese")).resolve()
            if not dest.is_relative_to(KERNEL):
                raise ValueError(name)
            data = archive.read(name)
            if sha256(data).hexdigest() != expected:
                raise ValueError(f"原场指纹不符 {name}")
            if name == HOST:
                data = bounded(data.decode("utf-8")).encode("utf-8")
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists() or dest.read_bytes() != data:
                dest.write_bytes(data)
            sources[name] = sha256(data).hexdigest()
    temp = BUILD / "temp"
    temp.mkdir(exist_ok=True)
    env = dict(os.environ, TMP=str(temp), TEMP=str(temp), TMPDIR=str(temp),
               CARGO_NET_OFFLINE="true", CARGO_TARGET_DIR=str(KERNEL / "target"))
    tools = {tool: subprocess.check_output([tool, "--version"], text=True).strip()
             for tool in ("rustc", "cargo", sys.executable)}
    tools["python"] = tools.pop(sys.executable)
    for name in ("rustc", "cargo"):
        if tools[name] != original["tools"][name]:
            raise ValueError(f"与第 2 场工具链不一致 {name}")
    command = ["cargo", "build", "--manifest-path", str(KERNEL / "Cargo.toml"),
               "--example", "r6", "--release", "--locked", "--offline", "-j", "1"]
    begin = perf_counter_ns()
    subprocess.run(command, cwd=ROOT, env=env, check=True)
    elapsed = perf_counter_ns() - begin
    native = sha256(NATIVE.read_bytes()).hexdigest()
    sources[NATIVE.relative_to(ROOT).as_posix()] = native
    script = Path(__file__).resolve()
    sources[script.relative_to(ROOT).as_posix()] = sha256(script.read_bytes()).hexdigest()
    info = dict(head=original["head"], profile="release", tools=tools, sources=sources,
                commands=[dict(command=command, elapsed_ns=elapsed)], build_ns=elapsed,
                native_sha256=native, snapshot=snapshot(sources), original_snapshot=original["snapshot"])
    (BUILD / "build.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    print(info["snapshot"], elapsed, NATIVE, flush=True)


if __name__ == "__main__":
    main()
