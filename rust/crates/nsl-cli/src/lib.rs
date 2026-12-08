#![forbid(unsafe_code)]
//! One-job bridge. Filesystem bootstrap belongs to this CLI host adapter only.
#[cfg(feature = "bridge-smoke")]
pub mod bridge_smoke;
mod config;
mod filesystem;
mod host;
mod process;
mod protocol;
mod worker;
pub use filesystem::load_host_profile;
#[cfg(feature = "bridge-smoke")]
pub use filesystem::load_runner_host_profile;
pub use host::{AssetSource, DevelopmentMockHost};
pub use process::*;
pub use protocol::{JobHost, RunnerError, RunnerErrorKind, runner_limits, serve_one};
pub use worker::*;
