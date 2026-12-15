//! Native NTFS tests. Use only a fresh, empty, disposable directory.
use super::*;
use std::{ffi::CStr, fs, process::Command};
use windows_sys::Win32::{
    Security::{
        Authorization::{
            ConvertSidToStringSidA, ConvertStringSecurityDescriptorToSecurityDescriptorA,
            SDDL_REVISION_1,
        },
        CreateWellKnownSid, WinWorldSid,
    },
    Storage::FileSystem::CreateDirectoryW,
};

fn world() -> User {
    let mut sid = User([0; SECURITY_MAX_SID_SIZE as usize / 4]);
    let mut len = SECURITY_MAX_SID_SIZE;
    // SAFETY: the output array holds a maximum-length SID.
    check(unsafe {
        CreateWellKnownSid(WinWorldSid, null_mut(), sid.0.as_mut_ptr().cast(), &mut len)
    })
    .unwrap();
    sid
}

// Apply the same protected DACL as the installed-client fixture at creation.
// Never take ownership of an existing directory or propagate changes to children.
fn fixture_descriptor(inheritance: &str, extra_ace: bool) -> Private {
    let user = User::current().unwrap();
    let mut text = null_mut();
    // SAFETY: Windows returns a NUL-terminated ASCII SID. Copy it before
    // releasing the LocalAlloc buffer. No file paths use the ANSI API.
    let sid = unsafe {
        check(ConvertSidToStringSidA(user.sid(), &mut text)).unwrap();
        let sid = CStr::from_ptr(text.cast()).to_owned();
        LocalFree(text.cast());
        sid
    };
    let sid = sid.to_str().unwrap();
    // Negative fixtures also grant Everyone FILE_READ_ATTRIBUTES.
    let extra = if extra_ace { "(A;;0x80;;;WD)" } else { "" };
    let sddl = format!("O:{sid}D:P(A;{inheritance};FA;;;{sid}){extra}\0");
    let mut descriptor = null_mut();
    // SAFETY: the NUL-terminated SDDL lives through conversion. Private
    // owns the resulting LocalAlloc buffer and frees it exactly once.
    unsafe {
        check(ConvertStringSecurityDescriptorToSecurityDescriptorA(
            sddl.as_ptr(),
            SDDL_REVISION_1,
            &mut descriptor,
            null_mut(),
        ))
        .unwrap();
    }
    Private(descriptor)
}

fn fixture_dir(path: PathBuf, extra_ace: bool) -> PathBuf {
    let descriptor = fixture_descriptor("OICI", extra_ace);
    let attrs = SECURITY_ATTRIBUTES {
        nLength: size_of::<SECURITY_ATTRIBUTES>() as u32,
        lpSecurityDescriptor: descriptor.0,
        bInheritHandle: 0,
    };
    // SAFETY: both the descriptor and NUL-terminated path live through creation.
    check(unsafe { CreateDirectoryW(wide(&path).as_ptr(), &attrs) }).unwrap();
    path
}

// Only the persistence mechanism is under test. No live station or keys.
fn state(generation: u64) -> State {
    serde_json::from_value(serde_json::json!({
        "policy": {
            "format": "fixture", "generation": generation, "station": "AA1AA",
            "issuer_spki_sha256": "", "issuer_cert_sha256": "",
            "local_cert_sha256": "", "peers_cert_sha256": {}
        },
        "crl": {"number": vec![0u8; 20], "issued": 1, "digest": vec![0u8; 32]},
        "keys": {}, "retired": []
    }))
    .unwrap()
}

#[test]
fn private_state_survives_locked_and_failed_replacements() {
    let scratch = tempfile::tempdir().unwrap();
    let dir = &fixture_dir(scratch.path().join("state"), false);
    let call = "AA1AA";
    locked(dir, call, |old| {
        assert!(old.is_none());
        assert!(locked(dir, call, |_| panic!("lock bypassed")).is_err());
        Ok(Some(state(1)))
    })
    .unwrap();
    let name = dir.join("station-AA1AA.json");
    let old = fs::read(&name).unwrap();
    let held = File::options()
        .read(true)
        .share_mode(FILE_SHARE_READ)
        .open(&name)
        .unwrap();
    let mut tried = false;
    assert!(
        locked(dir, call, |value| {
            assert_eq!(value.unwrap().policy.generation, 1);
            tried = true;
            Ok(Some(state(2)))
        })
        .is_err()
    );
    assert!(tried);
    drop(held);
    assert_eq!(fs::read(&name).unwrap(), old);
    assert_eq!(fs::read_dir(dir).unwrap().count(), 2);
    locked(dir, call, |value| {
        assert_eq!(value.unwrap().policy.generation, 1);
        Ok(Some(state(2)))
    })
    .unwrap();
    locked(dir, call, |value| {
        assert_eq!(value.unwrap().policy.generation, 2);
        Ok(None)
    })
    .unwrap();
    let alias = dir.join("alias");
    for path in [&name, &dir.join("station-AA1AA.lock")] {
        fs::hard_link(path, &alias).unwrap();
        assert!(locked(dir, call, |_| panic!("hard link followed")).is_err());
        fs::remove_file(&alias).unwrap();
    }
    fs::write(&name, &old[..old.len() - 1]).unwrap();
    assert!(locked(dir, call, |_| panic!("damaged state accepted")).is_err());
}

#[test]
fn rejects_substituted_oversized_and_exposed_records() {
    let scratch = tempfile::tempdir().unwrap();
    let dir = &fixture_dir(scratch.path().join("state"), false);
    locked(dir, "AA1AA", |_| Ok(Some(state(1)))).unwrap();
    let name = dir.join("station-AA1AA.json");
    let swapped = dir.join("station-BB2BB.json");
    fs::rename(&name, &swapped).unwrap();
    assert!(locked(dir, "BB2BB", |_| panic!("station mismatch accepted")).is_err());
    fs::rename(&swapped, &name).unwrap();
    let bytes = fs::read(&name).unwrap();
    File::options()
        .write(true)
        .open(&name)
        .unwrap()
        .set_len(super::super::STATE_LIMIT + 1)
        .unwrap();
    assert!(locked(dir, "AA1AA", |_| panic!("oversized record accepted")).is_err());
    fs::write(&name, &bytes).unwrap();
    locked(dir, "AA1AA", |_| Ok(None)).unwrap();
    // Recreate the same valid record with only its ACL changed.
    fs::remove_file(&name).unwrap();
    fixture_descriptor("", true)
        .exclusive(&name, true)
        .unwrap()
        .write_all(&bytes)
        .unwrap();
    let error = locked(dir, "AA1AA", |_| panic!("file with extra ACE accepted")).unwrap_err();
    assert!(
        error
            .to_string()
            .contains("state file requires a private current-user ACL")
    );
    assert!(error.to_string().contains("exactly one access entry"));
}

#[test]
fn rejects_foreign_owner_extra_access_and_nonlocal_paths() {
    let scratch = tempfile::tempdir().unwrap();
    let dir = &fixture_dir(scratch.path().join("state"), false);
    let user = User::current().unwrap();
    directories(dir, &user).unwrap();
    let error = directories(dir, &world())
        .err()
        .expect("wrong owner accepted");
    assert!(error.to_string().contains("owner mismatch"));
    let dir = &fixture_dir(scratch.path().join("exposed"), true);
    let error = locked(dir, "AA1AA", |_| panic!("extra ACE accepted")).unwrap_err();
    assert!(
        error
            .to_string()
            .contains("state directory requires a private current-user ACL")
    );
    assert!(error.to_string().contains("exactly one access entry"));
    for path in [
        r"\\host\share\foo",
        r"\\?\C:\private",
        r"\\.\nul",
        "relative",
    ] {
        assert!(directories(Path::new(path), &user).is_err());
    }
}

#[test]
fn rejects_directory_junction_at_any_depth() {
    let scratch = tempfile::tempdir().unwrap();
    let root = scratch.path();
    let target = fixture_dir(root.join("real"), false);
    let sub = fixture_dir(target.join("sub"), false);
    let alias = root.join("alias");
    assert!(target.is_absolute() && alias.is_absolute());
    // Keep paths out of the command text and independent of the shell's cwd.
    let shell = PathBuf::from(std::env::var_os("SystemRoot").unwrap())
        .join("System32/WindowsPowerShell/v1.0/powershell.exe");
    let status = Command::new(shell)
        .env("LW_TEST_ALIAS", &alias)
        .env("LW_TEST_TARGET", &target)
        .args(["-NoProfile", "-NonInteractive", "-Command"])
        .arg(
            r#"$ErrorActionPreference = 'Stop'
            New-Item -ItemType Junction -Path $env:LW_TEST_ALIAS -Value $env:LW_TEST_TARGET | Out-Null
            if ((Get-Item -LiteralPath $env:LW_TEST_ALIAS).LinkType -ne 'Junction') {
                throw 'Expected a directory junction'
            }"#,
        )
        .status()
        .unwrap();
    assert!(status.success(), "junction creation failed: {status}");
    // Confirm that each alias leads to the very same usable private directory.
    let user = User::current().unwrap();
    for (direct, linked) in [(target, alias.clone()), (sub, alias.join("sub"))] {
        directories(&direct, &user).unwrap();
        assert_eq!(
            fs::canonicalize(&linked).unwrap(),
            fs::canonicalize(direct).unwrap()
        );
        assert!(directories(&linked, &user).is_err());
    }
    fs::remove_dir(alias).unwrap();
}
