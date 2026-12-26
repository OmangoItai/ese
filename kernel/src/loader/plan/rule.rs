//! Typed numeric input. Flatten binary expressions during extraction so no
//! Python objects, recursive Rust calls or unresolved operands reach expansion.
use super::{Decimal, FromPyObject};
use pyo3::{exceptions::PyValueError, PyAny, PyResult};
use std::collections::BTreeSet;

#[derive(FromPyObject)]
enum Node<'a> {
    #[pyo3(transparent)]
    Literal(Decimal),
    Reference {
        #[pyo3(attribute("ref"))]
        key: String,
    },
    Binary {
        op: String,
        left: &'a PyAny,
        right: &'a PyAny,
    },
    Uniform {
        low: Decimal,
        high: Decimal,
    },
    Normal {
        mu: Decimal,
        sigma: Decimal,
        log: bool,
    },
    Choice {
        values: Vec<Decimal>,
        weights: Option<Vec<Decimal>>,
    },
}

pub(crate) enum NumericRule {
    Constant(Decimal),
    Expression(Vec<Instruction>),
    Uniform(Decimal, Decimal),
    Normal(Decimal, Decimal, bool),
    Choice(Vec<Decimal>, Option<Vec<Decimal>>),
}

pub(crate) enum Instruction {
    Literal(Decimal),
    Reference(String),
    Binary(String),
}

impl<'py> FromPyObject<'py> for NumericRule {
    fn extract(obj: &'py PyAny) -> PyResult<Self> {
        enum Task<'a> {
            Read(&'a PyAny),
            Apply(String, usize),
        }
        let mut tasks = vec![Task::Read(obj)];
        let mut active = BTreeSet::new();
        let mut code = Vec::new();
        while let Some(task) = tasks.pop() {
            let node = match task {
                Task::Read(raw) => raw,
                Task::Apply(op, address) => {
                    active.remove(&address);
                    code.push(Instruction::Binary(op));
                    continue;
                }
            };
            match node.extract::<Node>()? {
                Node::Literal(value) if tasks.is_empty() => return Ok(Self::Constant(value)),
                Node::Literal(value) => code.push(Instruction::Literal(value)),
                Node::Reference { key } => code.push(Instruction::Reference(key)),
                Node::Binary { op, left, right } => {
                    let address = node.as_ptr() as usize;
                    if !active.insert(address) {
                        return Err(PyValueError::new_err("REFERENCE: cyclic expression"));
                    }
                    tasks.push(Task::Apply(op, address));
                    tasks.push(Task::Read(right));
                    tasks.push(Task::Read(left));
                }
                _ if !tasks.is_empty() => {
                    return Err(PyValueError::new_err("SCHEMA: nested distribution"))
                }
                Node::Uniform { low, high } => return Ok(Self::Uniform(low, high)),
                Node::Normal { mu, sigma, log } => return Ok(Self::Normal(mu, sigma, log)),
                Node::Choice { values, weights } => return Ok(Self::Choice(values, weights)),
            }
        }
        Ok(Self::Expression(code))
    }
}

impl NumericRule {
    pub(super) fn nonzero(&self) -> bool {
        !matches!(self,Self::Constant(n) if n.digits == "0")
    }

    pub(super) fn working_bytes(&self) -> u64 {
        // Two 4096-digit integers per rational, plus the expression stack,
        // cumulative weights, owned text and temporaries during preparation.
        let slots = match self {
            Self::Constant(d) => return 512 + d.digits.len() as u64,
            Self::Expression(ops) => ops.len(),
            Self::Choice(values, _) => values.len().saturating_mul(2),
            _ => 3,
        };
        16384u64.saturating_mul(slots as u64 + 1)
    }
}

#[derive(FromPyObject)]
pub(crate) enum ProductRule {
    #[pyo3(transparent)]
    Explicit(Vec<u32>),
    Sample {
        k: u32,
        candidates: Vec<CandidateGood>,
    },
}

#[derive(FromPyObject)]
pub(crate) struct CandidateGood {
    pub good_id: u32,
    pub good_key: String,
}

impl ProductRule {
    pub(super) fn width(&self) -> u64 {
        match self {
            Self::Explicit(ids) => ids.len() as u64,
            Self::Sample { k, .. } => u64::from(*k),
        }
    }

    pub(super) fn contains(&self, id: u32) -> bool {
        match self {
            Self::Explicit(ids) => ids.binary_search(&id).is_ok(),
            Self::Sample { k, candidates } => {
                *k > 0 && candidates.binary_search_by_key(&id, |g| g.good_id).is_ok()
            }
        }
    }
}
