#![forbid(unsafe_code)]
//! NeX wire and process classification contracts. No OS process, transport,
//! worker or business I/O is owned here.
mod job;
mod process;
mod progress;
mod progress_sink;
mod result;
mod structured;
mod wire;
pub use job::*;
pub use process::*;
pub use progress::*;
pub use progress_sink::*;
pub use result::*;
pub use structured::{
    MAX_INTEGRATION_STRING_BYTES, MAX_INTEGRATION_VALUE_DEPTH, MAX_INTEGRATION_VALUE_NODES,
    StructuredInputs, StructuredRuntimeContext,
};
pub use wire::{
    IntegrationError, IntegrationErrorKind, IntegrationLimits, MAX_INTEGRATION_DOCUMENT_BYTES,
};
