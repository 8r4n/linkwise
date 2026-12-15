//! Native NTFS tests. Use only a fresh, empty, disposable directory.
use super::*;
use std::{fs, process::Command};
use windows_sys::Win32::{
    Security::{
        ACL_REVISION, AddAccessAllowedAceEx, Authorization::SetSecurityInfo, CreateWellKnownSid,
        InitializeAcl, PROTECTED_DACL_SECURITY_INFORMATION, WinWorldSid,
    },
    Storage::FileSystem::{WRITE_DAC, WRITE_OWNER},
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

fn provision(path: &Path, extra_ace: bool) {
    let file = File::options()
        .access_mode(WRITE_DAC | WRITE_OWNER)
        .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT)
        .open(path)
        .unwrap();
    let user = User::current().unwrap();
    let mut storage = [0u32; 64];
    let acl = storage.as_mut_ptr().cast();
    // SAFETY: InitializeAcl receives a DWORD-aligned scratch buffer with
    // room for both ACEs. Windows copies the SIDs and descriptor contents.
    unsafe {
        check(InitializeAcl(
            acl,
            size_of_val(&storage) as u32,
            ACL_REVISION,
        ))
        .unwrap();
        check(AddAccessAllowedAceEx(
            acl,
            ACL_REVISION,
            if path.is_dir() {
                CONTAINER_INHERIT_ACE | OBJECT_INHERIT_ACE
            } else {
                0
            },
            FILE_ALL_ACCESS,
            user.sid(),
        ))
        .unwrap();
        if extra_ace {
            check(AddAccessAllowedAceEx(
                acl,
                ACL_REVISION,
                0,
                FILE_READ_ATTRIBUTES,
                world().sid(),
            ))
            .unwrap();
        }
        assert_eq!(
            SetSecurityInfo(
                file.as_raw_handle(),
                SE_FILE_OBJECT,
                OWNER_SECURITY_INFORMATION
                    | DACL_SECURITY_INFORMATION
                    | PROTECTED_DACL_SECURITY_INFORMATION,
                user.sid(),
                null_mut(),
                acl,
                null_mut()
            ),
            ERROR_SUCCESS
        );
    }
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
    let dir = scratch.path();
    provision(dir, false);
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
    let dir = scratch.path();
    provision(dir, false);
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
    fs::write(&name, bytes).unwrap();
    locked(dir, "AA1AA", |_| Ok(None)).unwrap();
    provision(&name, true);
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
    let dir = scratch.path();
    provision(dir, false);
    let user = User::current().unwrap();
    directories(dir, &user).unwrap();
    let error = directories(dir, &world())
        .err()
        .expect("wrong owner accepted");
    assert!(error.to_string().contains("owner mismatch"));
    provision(dir, true);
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
    let target = root.join("real");
    fs::create_dir(&target).unwrap();
    provision(&target, false);
    fs::create_dir(target.join("sub")).unwrap();
    provision(&target.join("sub"), false);
    let shell = PathBuf::from(std::env::var_os("SystemRoot").unwrap()).join("System32/cmd.exe");
    let status = Command::new(shell)
        .current_dir(root)
        .args(["/d", "/c", "mklink", "/J", "alias", "real"])
        .status()
        .unwrap();
    assert!(status.success());
    let user = User::current().unwrap();
    directories(&target.join("sub"), &user).unwrap();
    assert!(directories(&root.join("alias"), &user).is_err());
    assert!(directories(&root.join("alias/sub"), &user).is_err());
    fs::remove_dir(root.join("alias")).unwrap();
}
