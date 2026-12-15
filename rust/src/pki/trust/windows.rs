//! Owner-only state on a local NTFS volume. The station account, launcher,
//! clock and parent paths are trusted, as for the Unix backend.
use super::{File, Path, PathBuf, Record, State, Write, io, other};
use std::{
    mem::{offset_of, size_of, size_of_val},
    os::windows::{
        ffi::OsStrExt,
        fs::OpenOptionsExt,
        io::{AsRawHandle, FromRawHandle, OwnedHandle},
    },
    path::{Component, Prefix},
    ptr::null_mut,
};
use windows_sys::Win32::{
    Foundation::{
        ERROR_FILE_NOT_FOUND, ERROR_SUCCESS, GENERIC_READ, GENERIC_WRITE, INVALID_HANDLE_VALUE,
        LocalFree,
    },
    Security::{
        ACCESS_ALLOWED_ACE, ACE_HEADER,
        Authorization::{GetSecurityInfo, SE_FILE_OBJECT},
        CONTAINER_INHERIT_ACE, CopySid, DACL_SECURITY_INFORMATION, EqualSid, GetAce, GetLengthSid,
        GetSecurityDescriptorControl, GetTokenInformation, IsValidAcl, OBJECT_INHERIT_ACE,
        OWNER_SECURITY_INFORMATION, PSECURITY_DESCRIPTOR, PSID, SE_DACL_PROTECTED,
        SECURITY_ATTRIBUTES, SECURITY_MAX_SID_SIZE, TOKEN_QUERY, TOKEN_USER, TokenUser,
    },
    Storage::FileSystem::{
        BY_HANDLE_FILE_INFORMATION, CREATE_NEW, CreateFileW, FILE_ALL_ACCESS,
        FILE_ATTRIBUTE_DIRECTORY, FILE_ATTRIBUTE_REPARSE_POINT, FILE_FLAG_BACKUP_SEMANTICS,
        FILE_FLAG_OPEN_REPARSE_POINT, FILE_FLAG_WRITE_THROUGH, FILE_READ_ATTRIBUTES,
        FILE_SHARE_NONE, FILE_SHARE_READ, FILE_SHARE_WRITE, FILE_TYPE_DISK, GetDriveTypeW,
        GetFileInformationByHandle, GetFileType, GetVolumeInformationW, MOVEFILE_REPLACE_EXISTING,
        MOVEFILE_WRITE_THROUGH, MoveFileExW, OPEN_ALWAYS, READ_CONTROL,
    },
    System::{
        SystemServices::ACCESS_ALLOWED_ACE_TYPE,
        Threading::{GetCurrentProcess, OpenProcessToken},
        WindowsProgramming::DRIVE_FIXED,
    },
};

fn check(ok: i32) -> io::Result<()> {
    if ok == 0 {
        Err(io::Error::last_os_error())
    } else {
        Ok(())
    }
}

// Store an owned, DWORD-aligned copy, never a pointer into the token buffer.
struct User([u32; SECURITY_MAX_SID_SIZE as usize / 4]);

impl User {
    fn current() -> io::Result<Self> {
        let mut user = Self([0; SECURITY_MAX_SID_SIZE as usize / 4]);
        let mut token = null_mut();
        // SAFETY: successful OpenProcessToken returns an owned handle. The
        // aligned buffer holds TOKEN_USER and the largest supported SID.
        unsafe {
            check(OpenProcessToken(
                GetCurrentProcess(),
                TOKEN_QUERY,
                &mut token,
            ))?;
            let token = OwnedHandle::from_raw_handle(token);
            let mut data = [0usize; 32];
            let mut returned = 0;
            check(GetTokenInformation(
                token.as_raw_handle(),
                TokenUser,
                data.as_mut_ptr().cast(),
                size_of_val(&data) as u32,
                &mut returned,
            ))?;
            let sid = (*data.as_ptr().cast::<TOKEN_USER>()).User.Sid;
            check(CopySid(
                SECURITY_MAX_SID_SIZE,
                user.0.as_mut_ptr().cast(),
                sid,
            ))?;
        }
        Ok(user)
    }

    fn sid(&self) -> PSID {
        self.0.as_ptr().cast_mut().cast()
    }

    fn private(&self, file: &File, directory: bool, stage: &str) -> io::Result<Private> {
        let (mut owner, mut acl, mut descriptor) = (null_mut(), null_mut(), null_mut());
        // SAFETY: the descriptor owns the SID, ACL and ACE pointers returned
        // by Windows. Read them only on success and free the descriptor once.
        let result = unsafe {
            GetSecurityInfo(
                file.as_raw_handle(),
                SE_FILE_OBJECT,
                OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
                &mut owner,
                null_mut(),
                &mut acl,
                null_mut(),
                &mut descriptor,
            )
        };
        if result != ERROR_SUCCESS {
            let error = io::Error::from_raw_os_error(result as i32);
            return Err(io::Error::new(
                error.kind(),
                format!("strict chat {stage} ACL read failed: {error}"),
            ));
        }
        let descriptor = Private(descriptor);
        let rejected = |reason: &str| {
            other(format!(
                "strict chat {stage} requires a private current-user ACL ({reason})"
            ))
        };
        let mut ace = null_mut();
        let (mut control, mut revision) = (0, 0);
        // Accept only one simple, full-control allow entry for this user.
        // Keep failures specific to the object and check, without logging SIDs.
        // SAFETY: the descriptor owns the pointers until it is dropped. Validate
        // the ACL, type and variable-sized entry before accessing the SID.
        unsafe {
            if owner.is_null() || EqualSid(self.sid(), owner) == 0 {
                return Err(rejected("owner mismatch"));
            }
            if acl.is_null() || IsValidAcl(acl) == 0 {
                return Err(rejected("missing or invalid DACL"));
            }
            if (*acl).AceCount != 1 {
                return Err(rejected("expected exactly one access entry"));
            }
            if GetSecurityDescriptorControl(descriptor.0, &mut control, &mut revision) == 0 {
                return Err(rejected("invalid descriptor control"));
            }
            if directory && control & SE_DACL_PROTECTED == 0 {
                return Err(rejected("directory DACL is unprotected"));
            }
            if GetAce(acl, 0, &mut ace) == 0 || ace.is_null() {
                return Err(rejected("unreadable access entry"));
            }
            let header = *ace.cast::<ACE_HEADER>();
            let offset = offset_of!(ACCESS_ALLOWED_ACE, SidStart);
            if u32::from(header.AceType) != ACCESS_ALLOWED_ACE_TYPE
                || usize::from(header.AceSize) != offset + GetLengthSid(self.sid()) as usize
            {
                return Err(rejected("expected a simple user allow entry"));
            }
            if directory
                && u32::from(header.AceFlags) != (OBJECT_INHERIT_ACE | CONTAINER_INHERIT_ACE)
            {
                return Err(rejected("expected directory inheritance flags OI and CI"));
            }
            if (*ace.cast::<ACCESS_ALLOWED_ACE>()).Mask != FILE_ALL_ACCESS {
                return Err(rejected("expected full control"));
            }
            if EqualSid(self.sid(), ace.byte_add(offset)) == 0 {
                return Err(rejected("access entry user mismatch"));
            }
        }
        Ok(descriptor)
    }
}

struct Private(PSECURITY_DESCRIPTOR);

impl Drop for Private {
    fn drop(&mut self) {
        // SAFETY: GetSecurityInfo allocated the owned buffer with LocalAlloc.
        unsafe {
            LocalFree(self.0);
        }
    }
}

impl Private {
    // Use the validated directory descriptor for new files, including its
    // owner. An elevated token can otherwise default to Administrators.
    fn exclusive(&self, path: &Path, new: bool) -> io::Result<File> {
        let security = SECURITY_ATTRIBUTES {
            nLength: size_of::<SECURITY_ATTRIBUTES>() as u32,
            lpSecurityDescriptor: self.0,
            bInheritHandle: 0,
        };
        let (mode, flags) = if new {
            (CREATE_NEW, FILE_FLAG_WRITE_THROUGH)
        } else {
            (OPEN_ALWAYS, FILE_FLAG_OPEN_REPARSE_POINT)
        };
        // SAFETY: both the descriptor and NUL-terminated name live through
        // the call. A successful result transfers a unique handle to File.
        let handle = unsafe {
            CreateFileW(
                wide(path).as_ptr(),
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_NONE,
                &security,
                mode,
                flags,
                null_mut(),
            )
        };
        if handle == INVALID_HANDLE_VALUE {
            return Err(io::Error::last_os_error());
        }
        // SAFETY: the handle is valid and has no other owner.
        Ok(unsafe { File::from_raw_handle(handle) })
    }
}

fn wide(path: &Path) -> Vec<u16> {
    path.as_os_str().encode_wide().chain(Some(0)).collect()
}

fn verify_object(file: &File, directory: bool) -> io::Result<()> {
    let mut info = BY_HANDLE_FILE_INFORMATION::default();
    // SAFETY: file is open and info points to the matching output structure.
    unsafe {
        if GetFileType(file.as_raw_handle()) != FILE_TYPE_DISK {
            return Err(other("strict chat requires a disk file"));
        }
        check(GetFileInformationByHandle(file.as_raw_handle(), &mut info))?;
    }
    if info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT != 0
        || (info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY != 0) != directory
        || (!directory && info.nNumberOfLinks != 1)
    {
        return Err(other("invalid or linked strict chat state object"));
    }
    Ok(())
}

// OPEN_REPARSE_POINT covers only the last component. Walk the hierarchy,
// keeping each handle without delete sharing until after the commit.
fn directories(dir: &Path, user: &User) -> io::Result<(Vec<File>, Private)> {
    let invalid = || other("strict chat requires a private local NTFS directory");
    let mut parts = dir.components();
    let Some(Component::Prefix(prefix)) = parts.next() else {
        return Err(invalid());
    };
    let Prefix::Disk(letter) = prefix.kind() else {
        return Err(invalid());
    };
    if parts.next() != Some(Component::RootDir) {
        return Err(invalid());
    }
    let mut path = PathBuf::from(format!("{}:\\", char::from(letter)));
    let root = wide(&path);
    let mut fs = [0u16; 32];
    // SAFETY: root is NUL terminated, optional outputs are null and the file
    // system name buffer length is given in UTF-16 code units.
    unsafe {
        if GetDriveTypeW(root.as_ptr()) != DRIVE_FIXED {
            return Err(invalid());
        }
        check(GetVolumeInformationW(
            root.as_ptr(),
            null_mut(),
            0,
            null_mut(),
            null_mut(),
            null_mut(),
            fs.as_mut_ptr(),
            fs.len() as u32,
        ))?;
    }
    if !fs
        .iter()
        .copied()
        .take_while(|ch| *ch != 0)
        .eq("NTFS".encode_utf16())
    {
        return Err(invalid());
    }
    let mut held = Vec::new();
    let mut parts = parts.peekable();
    while let Some(component) = parts.next() {
        let Component::Normal(name) = component else {
            return Err(invalid());
        };
        let bytes = name.as_encoded_bytes();
        if bytes.contains(&b':') || bytes.ends_with(b" ") || bytes.ends_with(b".") {
            return Err(invalid());
        }
        path.push(name);
        let access = FILE_READ_ATTRIBUTES
            | if parts.peek().is_none() {
                READ_CONTROL
            } else {
                0
            };
        let file = File::options()
            .access_mode(access)
            .share_mode(FILE_SHARE_READ | FILE_SHARE_WRITE)
            .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT)
            .open(&path)?;
        verify_object(&file, true)?;
        held.push(file);
    }
    let descriptor = user.private(held.last().ok_or_else(invalid)?, true, "state directory")?;
    Ok((held, descriptor))
}

fn commit(
    dir: &Path,
    name: &Path,
    state: &State,
    user: &User,
    descriptor: &Private,
    replace: bool,
) -> io::Result<()> {
    let bytes = Record::encode(state)?;
    let mut file =
        tempfile::Builder::new().make_in(dir, |path| descriptor.exclusive(path, true))?;
    verify_object(file.as_file(), false)?;
    user.private(file.as_file(), false, "temporary file")?;
    file.write_all(&bytes)?;
    file.as_file().sync_all()?;
    // Close the exclusive temp handle before the same-directory NTFS rename.
    // Never request a copy/delete fallback, or overwrite on initial install.
    let mut temporary = file.into_temp_path();
    let flags = MOVEFILE_WRITE_THROUGH
        | if replace {
            MOVEFILE_REPLACE_EXISTING
        } else {
            0
        };
    // SAFETY: both filenames are NUL-terminated and live through the call.
    check(unsafe { MoveFileExW(wide(&temporary).as_ptr(), wide(name).as_ptr(), flags) })?;
    temporary.disable_cleanup(true);
    Ok(())
}

pub(super) fn locked(
    dir: &Path,
    call: &str,
    change: impl FnOnce(Option<State>) -> io::Result<Option<State>>,
) -> io::Result<()> {
    let user = User::current()?;
    let (_parents, descriptor) = directories(dir, &user)?;
    // A fixed prefix keeps calls such as CON from naming a DOS device.
    let name = dir.join(format!("station-{call}.json"));
    let lock = descriptor.exclusive(&dir.join(format!("station-{call}.lock")), false)?;
    verify_object(&lock, false)?;
    user.private(&lock, false, "lock file")?;
    let saved = match File::options()
        .read(true)
        .share_mode(FILE_SHARE_READ)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
        .open(&name)
    {
        Ok(file) => {
            verify_object(&file, false)?;
            user.private(&file, false, "state file")?;
            Some(Record::read(file, call)?)
        }
        Err(e) if e.raw_os_error() == Some(ERROR_FILE_NOT_FOUND as i32) => None,
        Err(e) => return Err(e),
    };
    let replace = saved.is_some();
    if let Some(next) = change(saved)? {
        commit(dir, &name, &next, &user, &descriptor, replace)?;
    }
    Ok(())
}

#[cfg(test)]
#[path = "windows_tests.rs"]
mod tests;
