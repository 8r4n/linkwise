//! Exclusive ownership of the named native audio devices across station runs.
use fs2::FileExt;
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File, OpenOptions},
    io,
    path::{Path, PathBuf},
};

use super::setup::Station;

/// File locks survive a station task being cancelled and release on process
/// exit. Keep lock files in place so a new process locks the same inode.
pub(super) struct StationLease {
    _devices: Vec<File>,
}

impl StationLease {
    pub(super) fn acquire(station: &Station) -> io::Result<Self> {
        Self::acquire_in(
            &lease_directory()?,
            &station.input.name,
            &station.output.name,
        )
    }

    fn acquire_in(root: &Path, input: &str, output: &str) -> io::Result<Self> {
        fs::create_dir_all(root)?;
        let mut devices = [input, output]
            .map(|name| format!("{:x}.lock", Sha256::digest(name.as_bytes())))
            .to_vec();
        devices.sort_unstable();
        devices.dedup();
        let mut files = Vec::with_capacity(devices.len());
        for device in devices {
            let mut options = OpenOptions::new();
            options.create(true).truncate(false).read(true).write(true);
            #[cfg(unix)]
            {
                use std::os::unix::fs::OpenOptionsExt;
                options.mode(0o600);
            }
            let file = options.open(root.join(device))?;
            FileExt::try_lock_exclusive(&file).map_err(|error| {
                io::Error::new(
                    error.kind(),
                    format!("native audio device is already owned or cannot be locked: {error}"),
                )
            })?;
            files.push(file);
        }
        Ok(Self { _devices: files })
    }
}

fn lease_directory() -> io::Result<PathBuf> {
    let variable = if cfg!(windows) {
        "LOCALAPPDATA"
    } else {
        "HOME"
    };
    let home = std::env::var_os(variable)
        .filter(|path| !path.is_empty())
        .ok_or_else(|| {
            io::Error::new(
                io::ErrorKind::NotFound,
                "native station lease directory unavailable",
            )
        })?;
    Ok(PathBuf::from(home).join(".linkwise").join("audio-leases"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn overlapping_devices_are_exclusive_across_station_receipts() {
        let directory = tempfile::tempdir().unwrap();
        let first =
            StationLease::acquire_in(directory.path(), "radio capture", "radio playback").unwrap();
        assert!(
            StationLease::acquire_in(directory.path(), "radio capture", "other output").is_err()
        );
        assert!(
            StationLease::acquire_in(directory.path(), "other input", "radio playback").is_err()
        );
        // Device names share the lock regardless of their direction or the
        // station configuration and journal paths used by the caller.
        assert!(
            StationLease::acquire_in(directory.path(), "radio playback", "other output").is_err()
        );
        let independent =
            StationLease::acquire_in(directory.path(), "independent input", "independent output")
                .unwrap();
        let files = fs::read_dir(directory.path()).unwrap().count();
        drop(first);
        StationLease::acquire_in(directory.path(), "radio playback", "radio capture").unwrap();
        drop(independent);
        // No process removes the stable lock files during release.
        assert_eq!(fs::read_dir(directory.path()).unwrap().count(), files);
    }

    #[test]
    fn one_device_can_serve_both_directions_and_is_released_on_drop() {
        let directory = tempfile::tempdir().unwrap();
        let lease = StationLease::acquire_in(directory.path(), "duplex", "duplex").unwrap();
        assert_eq!(lease._devices.len(), 1);
        assert!(StationLease::acquire_in(directory.path(), "duplex", "duplex").is_err());
        drop(lease);
        StationLease::acquire_in(directory.path(), "duplex", "duplex").unwrap();
    }
}
