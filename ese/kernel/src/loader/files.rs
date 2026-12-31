use super::{invalid, InitialWorld};
use crate::{bindings::world::world_fingerprint, encode_world};
use pyo3::{exceptions::PyIOError, prelude::*};
use same_file::Handle;
use std::{
    fs::File,
    io::{self, Write},
    path::{Path, PathBuf},
};
use tempfile::Builder;

pub(super) struct Source {
    canonical: PathBuf,
    handle: Handle,
}

impl Source {
    pub fn open(path: &Path) -> io::Result<Self> {
        Ok(Self {
            canonical: path.canonicalize()?,
            handle: Handle::from_path(path)?,
        })
    }

    fn guard(&self, destination: &Path) -> io::Result<()> {
        let exists = destination.try_exists()?;
        let canonical = if exists {
            destination.canonicalize()?
        } else {
            let parent = destination
                .parent()
                .filter(|p| !p.as_os_str().is_empty())
                .unwrap_or_else(|| Path::new("."));
            parent.canonicalize()?.join(
                destination
                    .file_name()
                    .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, "缺少文件名"))?,
            )
        };
        let same_path = self.canonical == canonical
            || cfg!(windows)
                && self.canonical.to_string_lossy().to_lowercase()
                    == canonical.to_string_lossy().to_lowercase();
        if same_path || (exists && self.handle == Handle::from_path(destination)?) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "不能覆盖加载来源及其别名",
            ));
        }
        Ok(())
    }
}

#[pyclass(frozen, get_all)]
pub(super) struct ExportReceipt {
    path: PathBuf,
    fingerprint: String,
    written_bytes: u64,
    durable: bool,
}

// No fallible work affecting the success of the export follows the commit.
// Losing directory sync means durability is unknown, not that the old file survived.
fn publish(
    path: &Path,
    overwrite: bool,
    source: Option<&Source>,
    write: impl FnOnce(&mut File) -> io::Result<()>,
) -> io::Result<bool> {
    let dir = path
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."));
    if let Some(source) = source {
        source.guard(path)?;
    }
    if !overwrite && path.try_exists()? {
        return Err(io::Error::new(io::ErrorKind::AlreadyExists, "目标已存在"));
    }
    let mut tmp = Builder::new().prefix(".ese-").tempfile_in(dir)?;
    write(tmp.as_file_mut())?;
    tmp.as_file_mut().flush()?;
    tmp.as_file().sync_all()?;
    let mut tmp = tmp.into_temp_path();
    // Windows can briefly deny replacement while another handle is open.
    // Only retry the rename, with the same synced file and overwrite policy.
    let mut delays_ms = [5, 15, 40, 100].into_iter();
    loop {
        if let Some(source) = source {
            source.guard(path)?;
        }
        let result = if overwrite {
            tmp.persist(path)
        } else {
            tmp.persist_noclobber(path)
        };
        let Err(failure) = result else { break };
        if cfg!(windows) && matches!(failure.error.raw_os_error(), Some(5 | 32 | 33)) {
            if let Some(ms) = delays_ms.next() {
                tmp = failure.path;
                std::thread::sleep(std::time::Duration::from_millis(ms));
                continue;
            }
        }
        return Err(io::Error::new(
            failure.error.kind(),
            format!("原子提交 {} 失败: {}", path.display(), failure.error),
        ));
    }
    Ok(File::open(dir)
        .and_then(|directory| directory.sync_all())
        .is_ok())
}

#[pyfunction]
pub(super) fn export(
    world: &InitialWorld,
    path: PathBuf,
    overwrite: bool,
) -> PyResult<ExportReceipt> {
    let bytes = encode_world(&world.world).map_err(invalid)?;
    let fingerprint = world_fingerprint(&bytes);
    if fingerprint != world.fingerprint || bytes.len() as u64 != world.estimate.disk {
        return Err(invalid("INTERNAL: 初始世界编码已改变"));
    }
    let durable = publish(&path, overwrite, world.source.as_deref(), |file| {
        file.write_all(&bytes)
    })
    .map_err(|e| PyIOError::new_err(e.to_string()))?;
    Ok(ExportReceipt {
        path,
        fingerprint,
        written_bytes: bytes.len() as u64,
        durable,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(windows)]
    #[test]
    fn locked_destination_preserves_old_bytes_until_atomic_replace() {
        use std::os::windows::fs::OpenOptionsExt;
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("test.bin");
        std::fs::write(&path, b"old").unwrap();
        // Allow reads but deny delete sharing, as an external reader can do.
        let reader = File::options()
            .read(true)
            .share_mode(1)
            .open(&path)
            .unwrap();
        let error = publish(&path, true, None, |f| f.write_all(b"new")).unwrap_err();
        assert!(error.to_string().contains("原子提交"));
        assert_eq!(std::fs::read(&path).unwrap(), b"old");
        assert_eq!(std::fs::read_dir(dir.path()).unwrap().count(), 1);
        let release = std::thread::spawn(move || {
            std::thread::sleep(std::time::Duration::from_millis(20));
            drop(reader);
        });
        let mut writes = 0;
        publish(&path, true, None, |f| {
            writes += 1;
            f.write_all(b"new")
        })
        .unwrap();
        release.join().unwrap();
        assert_eq!(writes, 1);
        assert_eq!(std::fs::read(path).unwrap(), b"new");
        assert_eq!(std::fs::read_dir(dir.path()).unwrap().count(), 1);
    }

    #[test]
    fn failed_write_never_replaces_or_leaks() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("test.bin");
        std::fs::write(&path, b"old").unwrap();
        let other = dir.path().join(".ese-unrelated");
        std::fs::write(&other, b"keep").unwrap();
        let result = publish(&path, true, None, |file| {
            file.write_all(b"partial")?;
            Err(io::Error::other("write fault"))
        });
        assert!(result.is_err());
        assert_eq!(std::fs::read(path).unwrap(), b"old");
        assert_eq!(std::fs::read(other).unwrap(), b"keep");
        assert_eq!(std::fs::read_dir(dir.path()).unwrap().count(), 2);
    }
}
