#![forbid(unsafe_code)]
#[cfg(not(feature = "bridge-smoke"))]
use nsl_cli::load_host_profile;
#[cfg(feature = "bridge-smoke")]
use nsl_cli::load_runner_host_profile;
use nsl_cli::{RunnerError, RunnerErrorKind, serve_one};
use std::{
    io::{self, Write},
    path::Path,
    process::ExitCode,
};
fn run() -> Result<(), RunnerError> {
    let args = std::env::args_os().collect::<Vec<_>>();
    if args.len() != 3 || args[1] != "--host-profile" {
        return Err(RunnerError(RunnerErrorKind::Usage));
    }
    #[cfg(not(feature = "bridge-smoke"))]
    let host = load_host_profile(Path::new(&args[2]))?;
    #[cfg(feature = "bridge-smoke")]
    let host = load_runner_host_profile(Path::new(&args[2]))?;
    #[cfg(feature = "bridge-smoke")]
    let host = host.as_ref();
    #[cfg(not(feature = "bridge-smoke"))]
    let host = &host;
    serve_one(&mut io::stdin().lock(), &mut io::stdout().lock(), host)
}
fn main() -> ExitCode {
    // Never let a panic payload/backtrace echo Job, fixture, principal or OS paths.
    std::panic::set_hook(Box::new(|_| {}));
    match std::panic::catch_unwind(run).unwrap_or(Err(RunnerError(RunnerErrorKind::Internal))) {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            let _ = writeln!(io::stderr().lock(), "{e}");
            ExitCode::from(1)
        }
    }
}
