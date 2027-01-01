use std::fs::OpenOptions;
use std::io::Write;

/// One call per tick. Never read observations back into a policy.
pub fn record(row: &[i64], _: &[usize]) -> i64 {
    let path = std::env::var_os("ESEY_COBWEB_TRACE").expect("missing cobweb trace path");
    let mut file = OpenOptions::new()
        .create(true)
        .append(true)
        .open(path)
        .expect("cannot open cobweb trace");
    writeln!(file, "{row:?}").expect("cannot append cobweb trace");
    1
}
