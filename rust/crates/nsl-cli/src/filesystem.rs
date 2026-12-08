use crate::{
    config::bad,
    host::{AssetSource, DevelopmentMockHost, MAX_PROFILE_BYTES, logical_path},
    protocol::*,
};
use nsl_core::{ValueData, ensure_no_credential_material};
use std::{
    fs::{self, File},
    path::{Path, PathBuf},
};
struct Files {
    root: PathBuf,
}
fn regular_read(path: &Path, max: usize) -> Result<Vec<u8>> {
    let metadata = fs::symlink_metadata(path).map_err(|_| bad())?;
    if !metadata.is_file() || metadata.file_type().is_symlink() || metadata.len() > max as u64 {
        return Err(bad());
    }
    let mut file = File::open(path).map_err(|_| bad())?;
    if !file.metadata().map_err(|_| bad())?.is_file() {
        return Err(bad());
    }
    bounded_read(&mut file, max, RunnerErrorKind::Configuration)
}
impl AssetSource for Files {
    fn read(&self, relative_path: &str, max_bytes: usize) -> Result<Vec<u8>> {
        logical_path(relative_path)?;
        let mut current = self.root.clone();
        for part in relative_path.split('/') {
            current.push(part);
            if fs::symlink_metadata(&current)
                .map_err(|_| bad())?
                .file_type()
                .is_symlink()
            {
                return Err(bad());
            }
        }
        let path = current.canonicalize().map_err(|_| bad())?;
        if !path.starts_with(&self.root) {
            return Err(bad());
        }
        regular_read(&path, max_bytes)
    }
}
/// Host-owned directory is stable throughout bootstrap. This portable adapter
/// rejects static symlink/escape/nonregular paths; it is not an adversarial
/// concurrent filesystem sandbox or an authentication service.
pub fn load_host_profile(path: &Path) -> Result<DevelopmentMockHost> {
    ensure_no_credential_material(&ValueData::String(path.to_string_lossy().into()))
        .map_err(|_| bad())?;
    let bytes = regular_read(path, MAX_PROFILE_BYTES)?;
    let path = path.canonicalize().map_err(|_| bad())?;
    let root = path.parent().ok_or_else(bad)?.to_owned();
    DevelopmentMockHost::from_profile(&bytes, &Files { root })
}

/// Feature-only smoke composition; the existing READ loader remains unchanged.
#[cfg(feature = "bridge-smoke")]
pub fn load_runner_host_profile(path: &Path) -> Result<Box<dyn JobHost>> {
    ensure_no_credential_material(&ValueData::String(path.to_string_lossy().into()))
        .map_err(|_| bad())?;
    let bytes = regular_read(path, MAX_PROFILE_BYTES)?;
    let d = crate::config::json(&bytes, MAX_PROFILE_BYTES)?;
    if crate::config::object(&d)?.get("mode") == Some(&ValueData::from("CONTROLLED_WRITE_MOCK")) {
        let path = path.canonicalize().map_err(|_| bad())?;
        let root = path.parent().ok_or_else(bad)?.to_owned();
        return Ok(Box::new(
            crate::bridge_smoke::ControlledMockHost::from_profile(&bytes, &Files { root })?,
        ));
    }
    Ok(Box::new(load_host_profile(path)?))
}
