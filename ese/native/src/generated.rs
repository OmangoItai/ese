//! The generated program re-exports these types instead of building a second
//! copy of the strategy runtime and marshalling every argument through JSON.
#[path = "../../compiler/numeric.rs"]
pub(crate) mod numeric;
#[path = "../../compiler/runtime.rs"]
pub mod runtime;
