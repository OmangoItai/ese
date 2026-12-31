//! Resolve references once, in canonical order, and precompute distribution
//! parameters. Only the current entity's variable values survive between fields.
use super::arithmetic::{self, checked, Choices};
use super::rule::{Instruction, NumericRule};
use super::{at, Bounds, NativeDiagnostic, NumericFieldPlan, OverrideSegment};
use crate::loader::{continuous, random::Stream};
use num_bigint::BigInt;
use num_rational::BigRational as Q;
use num_traits::{One, Signed, ToPrimitive};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Copy)]
pub(super) enum Target {
    Variable,
    Population,
    Fixed,
}

#[derive(Clone, Copy, Default)]
struct Flags {
    random: bool,
    continuous: bool,
}

enum Op {
    Literal(Q),
    Variable(usize),
    Binary(String),
}
enum Source {
    Literal(Q),
    Uniform(Q, Q),
    Integer(BigInt, u128),
    Normal(f64, f64, bool),
    Choice(Choices),
    Expression(Vec<Op>),
}
struct Symbol {
    index: usize,
    flags: Flags,
    constant: Option<Q>,
}
type Symbols = BTreeMap<String, Symbol>;

fn exact_expression(ops: &[Op], vars: &[Q]) -> Result<Q, String> {
    let mut stack = Vec::with_capacity(ops.len());
    for op in ops {
        let v = match op {
            Op::Literal(v) => v.clone(),
            Op::Variable(index) => vars[*index].clone(),
            Op::Binary(op) => {
                let right = stack.pop().unwrap();
                let left = stack.pop().unwrap();
                arithmetic::apply(op, left, right)?
            }
        };
        stack.push(v);
    }
    Ok(stack.pop().unwrap())
}

struct Program {
    source: Source,
    flags: Flags,
    stored: Option<i64>,
    location: u32,
}

impl Program {
    fn new(
        input: &NumericRule,
        symbols: &Symbols,
        target: Target,
        location: u32,
    ) -> Result<Self, String> {
        let integer = matches!(target, Target::Population);
        let mut flags = Flags::default();
        let source = match input {
            NumericRule::Constant(d) => Source::Literal(d.exact()?),
            NumericRule::Expression(code) => {
                let mut ops = Vec::with_capacity(code.len());
                let mut depth = 0;
                for op in code {
                    ops.push(match op {
                        Instruction::Literal(d) => {
                            depth += 1;
                            Op::Literal(d.exact()?)
                        }
                        Instruction::Reference(name) => {
                            let symbol = symbols
                                .get(name)
                                .ok_or_else(|| format!("REFERENCE: unresolved variable {name}"))?;
                            flags.random |= symbol.flags.random;
                            flags.continuous |= symbol.flags.continuous;
                            depth += 1;
                            match &symbol.constant {
                                Some(value) => Op::Literal(value.clone()),
                                None => Op::Variable(symbol.index),
                            }
                        }
                        Instruction::Binary(op) => {
                            if depth < 2
                                || !matches!(
                                    op.as_str(),
                                    "Add" | "Sub" | "Mul" | "Div" | "Min" | "Max"
                                )
                            {
                                return Err("SCHEMA: invalid binary operation".into());
                            }
                            depth -= 1;
                            Op::Binary(op.clone())
                        }
                    });
                }
                if depth != 1 {
                    return Err("SCHEMA: invalid expression".into());
                }
                // Fold only an entirely deterministic expression. Folding a
                // subtree inside a floating expression would change rounding.
                if flags.random {
                    Source::Expression(ops)
                } else {
                    Source::Literal(exact_expression(&ops, &[])?)
                }
            }
            NumericRule::Uniform(a, b) => {
                flags.random = true;
                let (a, b) = (a.exact()?, b.exact()?);
                if b < a {
                    return Err("NUMERIC: reversed uniform range".into());
                }
                if integer {
                    if !a.is_integer() || !b.is_integer() {
                        return Err("NUMERIC: integral uniform endpoints required".into());
                    }
                    let n = (b.to_integer() - a.to_integer() + BigInt::one())
                        .to_u128()
                        .filter(|n| *n <= (1u128 << 64))
                        .ok_or("CAPACITY: uniform integer range exceeds 2^64")?;
                    Source::Integer(a.to_integer(), n)
                } else {
                    let width = checked(b - &a)?;
                    Source::Uniform(a, width)
                }
            }
            NumericRule::Normal(mu, sigma, log) => {
                flags = Flags {
                    random: true,
                    continuous: true,
                };
                let sigma = sigma.exact()?;
                if sigma.is_negative() {
                    return Err("NUMERIC: negative sigma".into());
                }
                Source::Normal(
                    continuous::from_rational(&mu.exact()?)?,
                    continuous::from_rational(&sigma)?,
                    *log,
                )
            }
            NumericRule::Choice(values, weights) => {
                flags.random = true;
                Source::Choice(Choices::new(values, weights.as_deref(), integer)?)
            }
        };
        if integer && flags.continuous {
            return Err("NUMERIC: continuous distribution used for population".into());
        }
        Ok(Self {
            source,
            flags,
            stored: None,
            location,
        })
    }

    fn evaluate(&self, stream: &Stream, i: u32, vars: &[Q]) -> Result<Q, String> {
        let mut draws = stream.at(u64::from(i));
        match &self.source {
            Source::Literal(v) => Ok(v.clone()),
            Source::Uniform(a, width) => arithmetic::uniform(a, width, draws.next_u64()?),
            Source::Integer(a, n) => checked(Q::from_integer(a + draws.below(*n)?)),
            Source::Normal(mu, sigma, log) => {
                continuous::to_rational(continuous::normal(draws.next_u64()?, *mu, *sigma, *log)?)
            }
            Source::Choice(choices) => choices.sample(draws.next_u64()?),
            Source::Expression(ops) if self.flags.continuous => {
                // A continuous expression rounds *each* operation, including
                // exact-only subtrees, before the next operation consumes it.
                let mut stack = Vec::with_capacity(ops.len());
                for op in ops {
                    let v = match op {
                        Op::Literal(v) => continuous::from_rational(v)?,
                        Op::Variable(index) => continuous::from_rational(&vars[*index])?,
                        Op::Binary(op) => {
                            let right = stack.pop().unwrap();
                            let left = stack.pop().unwrap();
                            continuous::binary(op, left, right)?
                        }
                    };
                    stack.push(v);
                }
                continuous::to_rational(stack.pop().unwrap())
            }
            Source::Expression(ops) => exact_expression(ops, vars),
        }
    }
}

struct Limits {
    low: Option<Q>,
    high: Option<Q>,
}
impl Limits {
    fn new(bounds: Option<&Bounds>, target: Target, precision: u32) -> Result<Self, String> {
        let bound = |d: &super::Decimal| -> Result<Q, String> {
            let q = d.exact()?;
            if !(q.clone() * BigInt::from(10).pow(precision)).is_integer() {
                return Err("NUMERIC: bound cannot be represented exactly".into());
            }
            if !matches!(target, Target::Variable) {
                arithmetic::write(&q, precision, matches!(target, Target::Population))?;
            }
            Ok(q)
        };
        let low = bounds.and_then(|b| b.low.as_ref()).map(bound).transpose()?;
        let high = bounds
            .and_then(|b| b.high.as_ref())
            .map(bound)
            .transpose()?;
        if matches!((&low,&high),(Some(a),Some(b)) if a>b) {
            return Err("NUMERIC: reversed bounds".into());
        }
        Ok(Self { low, high })
    }

    fn exceeds(&self, v: &Q) -> Option<(&Q, bool)> {
        if let Some(a) = &self.low {
            if v < a {
                return Some((a, false));
            }
        }
        self.high.as_ref().filter(|&b| v > b).map(|b| (b, true))
    }
}

pub(super) struct Channel {
    pub path: String,
    stream: Stream,
}
impl Channel {
    pub fn new(seed: u64, batch: &str, path: String) -> Self {
        let stream = Stream::new(seed, "entity", batch, &format!("f:{path}"));
        Self { path, stream }
    }
}

pub(super) struct Field {
    base: Program,
    segments: Vec<OverrideSegment<Program>>,
    limits: Limits,
    precision: u32,
    target: Target,
}

impl Field {
    fn build(input: &NumericFieldPlan, ctx: &Context, target: Target) -> Result<Self, String> {
        let precision = if matches!(target, Target::Population) {
            0
        } else {
            ctx.precision
        };
        let limits = Limits::new(input.bounds.as_ref(), target, precision)?;
        let prepare = |rule: &NumericRule, source| -> Result<Program, String> {
            let mut p = Program::new(rule, &ctx.symbols, target, source)?;
            if let Source::Literal(q) = &p.source {
                if limits.exceeds(q).is_some() {
                    return Err("NUMERIC: constant outside bounds".into());
                }
                p.stored = Some(arithmetic::write(
                    q,
                    precision,
                    matches!(target, Target::Population),
                )?);
            }
            Ok(p)
        };
        let base = prepare(&input.base, ctx.source)?;
        let segments = input
            .segments
            .iter()
            .map(|s| {
                Ok(OverrideSegment {
                    start: s.start,
                    stop: s.stop,
                    rule: prepare(&s.rule, s.source)?,
                    source: s.source,
                })
            })
            .collect::<Result<_, String>>()?;
        Ok(Self {
            base,
            segments,
            limits,
            precision,
            target,
        })
    }

    pub fn get(&self, ctx: &mut Context, channel: &Channel, i: u32) -> Result<i64, String> {
        let p = at(&self.base, &self.segments, i);
        if let Some(x) = p.stored {
            return Ok(x);
        }
        let q = ctx.eval(p, &self.limits, channel, i)?;
        arithmetic::write(
            &q,
            self.precision,
            matches!(self.target, Target::Population),
        )
        .map_err(|e| format!("{e} {}[{i}].{}", ctx.batch, channel.path))
    }
}

struct Variable {
    program: Program,
    limits: Limits,
    channel: Channel,
}

pub(super) struct Context {
    seed: u64,
    batch: String,
    source: u32,
    precision: u32,
    variables: Vec<Variable>,
    values: Vec<Q>,
    symbols: Symbols,
    warnings: BTreeMap<(String, bool), NativeDiagnostic>,
}

impl Context {
    pub fn new(seed: u64, batch: &super::BatchPlan, precision: u32) -> Result<Self, String> {
        let mut symbols = Symbols::new();
        let mut variables = Vec::new();
        // Kahn's algorithm with a lexical tie-break. Reject arbitrary valid
        // topological permutations too: order determines diagnostic priority.
        let mut remaining = BTreeMap::new();
        let mut users: BTreeMap<&str, Vec<&str>> = BTreeMap::new();
        let mut ready = BTreeSet::new();
        for v in &batch.variables {
            let mut deps = BTreeSet::new();
            if let NumericRule::Expression(code) = &v.rule {
                for op in code {
                    if let Instruction::Reference(key) = op {
                        deps.insert(key.as_str());
                    }
                }
            }
            if v.key.is_empty() || remaining.insert(v.key.as_str(), deps.len()).is_some() {
                return Err("SCHEMA: invalid or duplicate variable".into());
            }
            if deps.is_empty() {
                ready.insert(v.key.as_str());
            }
            for key in deps {
                users.entry(key).or_default().push(&v.key);
            }
        }
        for (index, v) in batch.variables.iter().enumerate() {
            if ready.pop_first() != Some(v.key.as_str()) {
                return Err(
                    "REFERENCE: variables missing, cyclic or not in canonical order".into(),
                );
            }
            if let Some(list) = users.get(v.key.as_str()) {
                for &key in list {
                    let n = remaining.get_mut(key).unwrap();
                    *n -= 1;
                    if *n == 0 {
                        ready.insert(key);
                    }
                }
            }
            let program = Program::new(&v.rule, &symbols, Target::Variable, batch.source)?;
            let limits = Limits::new(v.bounds.as_ref(), Target::Variable, precision)?;
            if matches!(&program.source,Source::Literal(x) if limits.exceeds(x).is_some()) {
                return Err("NUMERIC: constant variable outside bounds".into());
            }
            let constant = match &program.source {
                Source::Literal(value) => Some(value.clone()),
                _ => None,
            };
            symbols.insert(
                v.key.clone(),
                Symbol {
                    index,
                    flags: program.flags,
                    constant,
                },
            );
            let path = format!("v:{}", v.key);
            let channel = Channel {
                stream: Stream::new(seed, "entity", &batch.key, &path),
                path,
            };
            variables.push(Variable {
                program,
                limits,
                channel,
            });
        }
        Ok(Self {
            seed,
            batch: batch.key.clone(),
            source: batch.source,
            precision,
            values: Vec::with_capacity(variables.len()),
            variables,
            symbols,
            warnings: BTreeMap::new(),
        })
    }

    pub fn field(&self, input: &NumericFieldPlan, integer: bool) -> Result<Field, String> {
        Field::build(
            input,
            self,
            if integer {
                Target::Population
            } else {
                Target::Fixed
            },
        )
    }
    pub fn channel(&self, path: &str) -> Channel {
        Channel::new(self.seed, &self.batch, path.to_owned())
    }

    fn eval(
        &mut self,
        p: &Program,
        limits: &Limits,
        channel: &Channel,
        i: u32,
    ) -> Result<Q, String> {
        let q = p
            .evaluate(&channel.stream, i, &self.values)
            .map_err(|e| format!("{e} {}[{i}].{}", self.batch, channel.path))?;
        let Some((bound, high)) = limits.exceeds(&q) else {
            return Ok(q);
        };
        if !p.flags.random {
            return Err(format!(
                "NUMERIC: constant outside bounds {}[{i}].{}",
                self.batch, channel.path
            ));
        }
        self.warnings
            .entry((channel.path.clone(), high))
            .and_modify(|w| w.count += 1)
            .or_insert_with(|| NativeDiagnostic {
                batch_key: self.batch.clone(),
                batch_index: i,
                field_path: channel.path.clone(),
                actual: q.to_string(),
                expected: bound.to_string(),
                message: format!(
                    "{}超出{}界，截取为 {bound}",
                    q,
                    if high { "上" } else { "下" }
                ),
                count: 1,
                source: p.location,
            });
        Ok(bound.clone())
    }

    pub fn begin(&mut self, i: u32) -> Result<(), String> {
        self.values.clear();
        if !self.variables.is_empty() {
            let variables = std::mem::take(&mut self.variables);
            for v in &variables {
                let q = self.eval(&v.program, &v.limits, &v.channel, i)?;
                self.values.push(q);
            }
            self.variables = variables;
        }
        Ok(())
    }

    pub fn diagnostics(self) -> Vec<NativeDiagnostic> {
        let mut warnings: Vec<_> = self.warnings.into_values().collect();
        warnings
            .sort_by(|a, b| (a.batch_index, &a.field_path).cmp(&(b.batch_index, &b.field_path)));
        warnings
    }
}

pub(super) fn price(
    rule: &NumericRule,
    precision: u32,
    stream: &Stream,
    index: u32,
) -> Result<i64, String> {
    let p = Program::new(rule, &Symbols::new(), Target::Fixed, 0)?;
    arithmetic::write(&p.evaluate(stream, index, &[])?, precision, false)
}

pub(super) fn validate_price(rule: &NumericRule, precision: u32) -> Result<(), String> {
    let p = Program::new(rule, &Symbols::new(), Target::Fixed, 0)?;
    if let Source::Literal(value) = p.source {
        arithmetic::write(&value, precision, false)?;
    }
    Ok(())
}
