//! Private setup storage. The caller controls the parent hierarchy. Walk
//! components without following links and never repair an existing ACL or mode.
use std::{
    fs::File,
    io::{self, Read},
    path::{Component, Path},
};

#[cfg(windows)]
use crate::pki::trust::windows::setup as platform;

fn checked(path: &Path) -> io::Result<&Path> {
    if !path.is_absolute()
        || path.file_name().is_none()
        || path.as_os_str().as_encoded_bytes().contains(&0)
        || path.components().any(|part| part == Component::ParentDir)
    {
        return Err(io::Error::other(
            "expected an absolute setup path without '..'",
        ));
    }
    #[cfg(windows)]
    for part in path.components() {
        let Component::Normal(name) = part else {
            continue;
        };
        let name = name
            .to_str()
            .ok_or_else(|| io::Error::other("invalid setup name"))?;
        // Win32 recognizes DOS devices even with an extension. Exclude
        // ambiguous normalized names and NTFS alternate data streams.
        let stem = name
            .split('.')
            .next()
            .unwrap()
            .trim_end()
            .to_ascii_uppercase();
        let device = matches!(
            stem.as_str(),
            "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$"
        ) || stem
            .strip_prefix("COM")
            .or_else(|| stem.strip_prefix("LPT"))
            .is_some_and(|n| {
                matches!(n, "¹" | "²" | "³") || (n.len() == 1 && n.as_bytes()[0].is_ascii_digit())
            });
        if device || name.contains(':') || name.ends_with([' ', '.']) {
            return Err(io::Error::other("reserved or ambiguous Windows setup name"));
        }
    }
    Ok(path)
}

pub(super) fn create_dir(path: &Path) -> io::Result<()> {
    platform::check_dir(checked(path)?, true)
}

pub(super) fn check_dir(path: &Path) -> io::Result<()> {
    platform::check_dir(checked(path)?, false)
}

pub(super) fn write_new(path: &Path, data: &[u8]) -> io::Result<()> {
    platform::write_new(checked(path)?, data)
}

fn read(path: &Path, limit: usize, private: bool) -> io::Result<Vec<u8>> {
    let file = platform::open_file(checked(path)?, private)?;
    let too_long = || io::Error::other("setup input exceeds the size limit");
    if file.metadata()?.len() > limit as u64 {
        return Err(too_long());
    }
    let mut bytes = Vec::new();
    file.take((limit as u64).saturating_add(1))
        .read_to_end(&mut bytes)?;
    if bytes.len() > limit {
        return Err(too_long());
    }
    Ok(bytes)
}

pub(super) fn read_private(path: &Path, limit: usize) -> io::Result<Vec<u8>> {
    read(path, limit, true)
}

pub(super) fn read_public(path: &Path, limit: usize) -> io::Result<Vec<u8>> {
    read(path, limit, false)
}

/// Keep this handle open for the whole operation. Never unlink a lock file.
pub(super) fn lock(dir: &Path) -> io::Result<File> {
    platform::lock(checked(dir)?, ".setup.lock")
}

#[cfg(unix)]
mod platform {
    use super::*;
    use rustix::fs::{self, AtFlags, Mode, OFlags};
    use std::{ffi::OsStr, io::Write, os::unix::fs::MetadataExt};

    fn safe_flags() -> OFlags {
        OFlags::CLOEXEC | OFlags::NOFOLLOW | OFlags::NONBLOCK | OFlags::NOCTTY
    }

    fn verify(file: &File, private: bool, directory: bool) -> io::Result<()> {
        let metadata = file.metadata()?;
        if metadata.is_dir() != directory
            || (!directory && (!metadata.is_file() || metadata.nlink() != 1))
        {
            return Err(io::Error::other("invalid or linked setup object"));
        }
        if private
            && (metadata.uid() != rustix::process::geteuid().as_raw()
                || metadata.mode() & 0o077 != 0)
        {
            return Err(io::Error::other("setup path must be private to its owner"));
        }
        Ok(())
    }

    fn directory(dir: &Path, create: bool, private: bool) -> io::Result<File> {
        let flags = safe_flags() | OFlags::RDONLY | OFlags::DIRECTORY;
        let mut current = File::from(fs::open("/", flags, Mode::empty())?);
        let mut components = dir.components().skip(1).peekable();
        while let Some(component) = components.next() {
            let Component::Normal(name) = component else {
                return Err(io::Error::other("invalid setup directory component"));
            };
            if create && components.peek().is_none() {
                match fs::mkdirat(&current, name, Mode::RWXU) {
                    Ok(()) => current.sync_all()?,
                    Err(rustix::io::Errno::EXIST) => (),
                    Err(error) => return Err(error.into()),
                }
            }
            current = File::from(fs::openat(&current, name, flags, Mode::empty())?);
        }
        verify(&current, private, true)?;
        Ok(current)
    }

    pub(super) fn check_dir(path: &Path, create: bool) -> io::Result<()> {
        directory(path, create, true).map(drop)
    }

    // Avoid opening devices or pipes. Recheck the actual handle after
    // O_NOFOLLOW | O_NONBLOCK, since a name alone cannot establish type.
    fn regular(parent: &File, name: &OsStr, allow_missing: bool) -> io::Result<()> {
        match fs::statat(parent, name, AtFlags::SYMLINK_NOFOLLOW) {
            Ok(stat) if fs::FileType::from_raw_mode(stat.st_mode).is_file() => Ok(()),
            Ok(_) => Err(io::Error::other("expected a regular setup file")),
            Err(rustix::io::Errno::NOENT) if allow_missing => Ok(()),
            Err(error) => Err(error.into()),
        }
    }

    pub(super) fn open_file(path: &Path, private: bool) -> io::Result<File> {
        let parent = directory(path.parent().unwrap(), false, private)?;
        let name = path.file_name().unwrap();
        regular(&parent, name, false)?;
        let file = File::from(fs::openat(
            &parent,
            name,
            safe_flags() | OFlags::RDONLY,
            Mode::empty(),
        )?);
        verify(&file, private, false)?;
        Ok(file)
    }

    pub(super) fn lock(dir: &Path, name: &str) -> io::Result<File> {
        let parent = directory(dir, false, true)?;
        regular(&parent, OsStr::new(name), true)?;
        let lock = File::from(fs::openat(
            &parent,
            name,
            safe_flags() | OFlags::RDWR | OFlags::CREATE,
            Mode::RUSR | Mode::WUSR,
        )?);
        verify(&lock, true, false)?;
        fs2::FileExt::try_lock_exclusive(&lock)?;
        Ok(lock)
    }

    // No path based reopen after checking the parent. Publish within the
    // same filesystem, with no intermediate partial file at the destination.
    fn publish(parent: &File, temporary: &str, name: &OsStr) -> io::Result<()> {
        #[cfg(any(target_os = "linux", target_os = "android", target_vendor = "apple"))]
        fs::renameat_with(parent, temporary, parent, name, fs::RenameFlags::NOREPLACE)?;
        #[cfg(not(any(target_os = "linux", target_os = "android", target_vendor = "apple")))]
        {
            fs::linkat(parent, temporary, parent, name, AtFlags::empty())?;
            fs::unlinkat(parent, temporary, AtFlags::empty())?;
        }
        Ok(())
    }

    pub(super) fn write_new(path: &Path, data: &[u8]) -> io::Result<()> {
        let parent = directory(path.parent().unwrap(), false, true)?;
        let temporary = format!(".setup-{}.tmp", uuid::Uuid::new_v4());
        let mut file = File::from(fs::openat(
            &parent,
            temporary.as_str(),
            safe_flags() | OFlags::WRONLY | OFlags::CREATE | OFlags::EXCL,
            Mode::RUSR | Mode::WUSR,
        )?);
        let mut stage = || -> io::Result<()> {
            verify(&file, true, false)?;
            file.write_all(data)?;
            file.sync_all()?;
            publish(&parent, &temporary, path.file_name().unwrap())
        };
        if let Err(error) = stage() {
            let _ = fs::unlinkat(&parent, temporary.as_str(), AtFlags::empty());
            return Err(error);
        }
        // A synchronization failure here can leave the new file visible.
        parent.sync_all()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{fs, path::PathBuf};

    fn sandbox() -> (tempfile::TempDir, PathBuf) {
        let scratch = tempfile::tempdir().unwrap();
        // Resolve only the trusted system temporary base (e.g. macOS /var).
        #[cfg(unix)]
        let root = scratch.path().canonicalize().unwrap();
        #[cfg(windows)]
        let root = scratch.path().to_owned();
        (scratch, root.join("station"))
    }

    #[test]
    fn create_once_bound_reads_and_never_replace() {
        let (_scratch, dir) = sandbox();
        assert!(check_dir(&dir).is_err());
        assert!(create_dir(&dir.join("missing-parent")).is_err());
        assert!(create_dir(Path::new("relative")).is_err());
        create_dir(&dir).unwrap();
        create_dir(&dir).unwrap();
        check_dir(&dir).unwrap();
        assert!(read_public(&dir, 1024).is_err());
        let file = dir.join("fixture");
        write_new(&file, b"data").unwrap();
        assert!(write_new(&file, b"replacement").is_err());
        assert_eq!(fs::read_dir(&dir).unwrap().count(), 1);
        for read in [read_private, read_public] {
            assert!(read(&file, 3).is_err());
            assert_eq!(read(&file, 4).unwrap(), b"data");
            assert!(read(&dir.join("../station/fixture"), 4).is_err());
        }
        fs::hard_link(&file, dir.join("alias")).unwrap();
        assert!(read_private(&file, 4).is_err());
        assert!(read_public(&file, 4).is_err());
    }

    #[test]
    fn lock_is_exclusive_reusable_and_rejects_aliases() {
        let (_scratch, dir) = sandbox();
        create_dir(&dir).unwrap();
        let guard = lock(&dir).unwrap();
        assert!(lock(&dir).is_err());
        drop(guard);
        drop(lock(&dir).unwrap());
        fs::hard_link(dir.join(".setup.lock"), dir.join("alias")).unwrap();
        assert!(lock(&dir).is_err());
    }

    #[cfg(unix)]
    #[test]
    fn refuse_exposed_files_and_directories_without_repairing_modes() {
        use std::os::unix::fs::PermissionsExt;
        let (_scratch, dir) = sandbox();
        create_dir(&dir).unwrap();
        let file = dir.join("fixture");
        write_new(&file, b"sample").unwrap();
        let mode = |path: &Path| fs::metadata(path).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode(&dir), 0o700);
        assert_eq!(mode(&file), 0o600);
        fs::set_permissions(&file, fs::Permissions::from_mode(0o644)).unwrap();
        assert!(read_private(&file, 6).is_err());
        fs::set_permissions(&dir, fs::Permissions::from_mode(0o755)).unwrap();
        assert!(check_dir(&dir).is_err());
        assert!(create_dir(&dir).is_err());
        assert!(lock(&dir).is_err());
        assert!(write_new(&dir.join("other"), b"").is_err());
        assert_eq!(mode(&dir), 0o755);
        assert_eq!(read_public(&file, 6).unwrap(), b"sample");
    }

    #[cfg(unix)]
    #[test]
    fn reject_links_at_each_level_including_dangling_targets() {
        use std::os::unix::fs::symlink;
        let (_scratch, dir) = sandbox();
        create_dir(&dir).unwrap();
        let file = dir.join("fixture");
        write_new(&file, b"original").unwrap();
        let alias = dir.with_file_name("alias");
        symlink(&dir, &alias).unwrap();
        assert!(create_dir(&alias).is_err());
        assert!(create_dir(&alias.join("sub")).is_err());
        assert!(write_new(&alias.join("other"), b"").is_err());
        symlink(&file, dir.join(".setup.lock")).unwrap();
        assert!(lock(&dir).is_err());
        for path in [alias.join("fixture"), dir.join(".setup.lock")] {
            assert!(read_private(&path, 8).is_err());
            assert!(read_public(&path, 8).is_err());
        }
        let dangling = dir.join("dangling");
        let absent = dir.join("absent");
        symlink(&absent, &dangling).unwrap();
        assert!(write_new(&dangling, b"").is_err());
        assert!(dangling.is_symlink());
        assert!(!absent.exists());
        assert_eq!(fs::read(file).unwrap(), b"original");
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn reject_fifo_without_a_writer() {
        let (_scratch, dir) = sandbox();
        create_dir(&dir).unwrap();
        let pipe = dir.join(".setup.lock");
        rustix::fs::mkfifoat(rustix::fs::CWD, &pipe, rustix::fs::Mode::RUSR).unwrap();
        assert!(read_public(&pipe, 1).is_err());
        assert!(read_private(&pipe, 1).is_err());
        assert!(lock(&dir).is_err());
    }

    #[cfg(windows)]
    #[test]
    fn reject_device_names_streams_and_ambiguous_components() {
        let (_scratch, dir) = sandbox();
        for name in ["NUL", "com1.pem", "Lpt³", "a.pem:stream", "name.", "a /b"] {
            assert!(checked(&dir.join(name)).is_err());
        }
    }
}
