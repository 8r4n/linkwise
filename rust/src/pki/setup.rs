//! Opt-in, offline first-run setup. No radio, service or global environment changes.
use super::*;
use std::{
    ffi::OsString,
    io::{IsTerminal, Write},
};

mod demo;
mod enroll;
mod profile;
mod request;
mod store;

const USAGE: &str = "linkwise pki setup — experimental native chat on isolated virtual links

  linkwise pki setup                             Guided setup in a terminal
  linkwise pki setup demo                        In-memory encrypted exchange
  linkwise pki setup request CALL DIR            Create or resume a private identity
  linkwise pki setup import CALL DIR PUBLIC PEER [PEER ...]
                                                 Build a profile and print its exact public manifest
  linkwise pki setup inspect FILE [STATE]        Read-only profile and enrollment report
  linkwise pki setup enroll FILE STATE SHA256    Confirm independent approval and check the profile

Use a separate private DIR per station. Its parent must already exist.
The signing key CALL.key is unencrypted PKCS#8. Keep it private.
Share only CALL.csr. Have the offline issuer authenticate the station and request.
PUBLIC must contain ca.pem, ca.crl, CALL.pem and one PEER.pem per approved peer.
FILE is DIR/CALL.json or an existing private strict profile. Use a separate private
STATE directory, outside DIR. Only enroll a new station with the exact manifest
SHA-256 authenticated independently by the issuer. Never approve a hash from
the import itself. For lost state, stop and restore a verified current backup.
Ordinary chat stays unencrypted by default. No call is started. See linkwise-pki(1).";

fn syntax(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, message)
}

fn absolute(value: &str) -> io::Result<PathBuf> {
    if value.is_empty() || value.chars().any(char::is_control) {
        return Err(syntax(
            "expected a nonempty path without control characters",
        ));
    }
    let path = std::path::absolute(value)?;
    if path
        .components()
        .any(|c| c == std::path::Component::ParentDir)
        || path
            .to_str()
            .is_none_or(|s| s.chars().any(char::is_control))
    {
        return Err(syntax(
            "use a Unicode path without control characters or '..'",
        ));
    }
    Ok(path)
}

fn station(call: &str) -> io::Result<()> {
    if !valid_call(call)
        || call.starts_with('-')
        || call.ends_with('-')
        || matches!(call, "CA" | "CON" | "AUX" | "NUL" | "PRN")
        || (call.len() == 4
            && (call.starts_with("COM") || call.starts_with("LPT"))
            && call.as_bytes()[3].is_ascii_digit())
    {
        return Err(syntax(
            "use a valid uppercase station callsign, not a reserved filename",
        ));
    }
    Ok(())
}

fn report(value: serde_json::Value) -> io::Result<()> {
    writeln!(io::stdout().lock(), "{value}")
}

fn exists(path: &Path) -> io::Result<bool> {
    match path.symlink_metadata() {
        Ok(_) => Ok(true),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(false),
        Err(error) => Err(error),
    }
}

fn request_station(call: &str, dir: &Path) -> io::Result<serde_json::Value> {
    station(call)?;
    store::create_dir(dir)?;
    let _guard = store::lock(dir)?;
    let key = dir.join(format!("{call}.key"));
    let csr = dir.join(format!("{call}.csr"));
    let profile = dir.join(format!("{call}.json"));
    if exists(&profile)? {
        return Err(other(
            "profile already exists, use setup inspect before continuing",
        ));
    }
    if !exists(&key)? {
        // Even an orphaned CSR could be a pending request. Never replace its key.
        for entry in std::fs::read_dir(dir)? {
            if entry?.file_name() != ".setup.lock" {
                return Err(other(
                    "new station needs an empty directory, inspect or recover existing credentials",
                ));
            }
        }
        let (private, public) = request::generate(call)?;
        store::write_new(&key, &private)?;
        store::write_new(&csr, &public)?;
    } else if !exists(&csr)? {
        let private = store::read_private(&key, PEM_LIMIT as usize)?;
        store::write_new(&csr, &request::request(call, &private)?)?;
    }
    let bytes = validate_request(call, dir)?;
    Ok(serde_json::json!({
        "status": "waiting_for_issuer", "station": call,
        "csr": csr, "csr_sha256": hex_sha256(&bytes),
        "next": "Give only the public CSR to the offline issuer. Confirm its fingerprint independently. Keep the unencrypted signing key private.",
    }))
}

fn validate_request(call: &str, dir: &Path) -> io::Result<Vec<u8>> {
    let private = store::read_private(&dir.join(format!("{call}.key")), PEM_LIMIT as usize)?;
    let csr = store::read_private(&dir.join(format!("{call}.csr")), PEM_LIMIT as usize)?;
    request::resume(call, &private, &csr)?;
    Ok(csr)
}

fn hex_sha256(bytes: &[u8]) -> String {
    display_fingerprint(&sha256(bytes)).replace(':', "")
}

pub(crate) fn run(args: &[OsString]) -> io::Result<()> {
    let words = args
        .iter()
        .map(|word| {
            word.to_str()
                .ok_or_else(|| syntax("setup requires Unicode arguments"))
        })
        .collect::<io::Result<Vec<_>>>()?;
    match words.as_slice() {
        [] if io::stdin().is_terminal() && io::stdout().is_terminal() => guided(),
        [] => Err(syntax(
            "guided setup needs a terminal, specify an action from linkwise pki setup --help",
        )),
        ["--help" | "-h"] => writeln!(io::stdout().lock(), "{USAGE}"),
        ["demo"] => demo::run(),
        ["request", call, dir] => report(request_station(call, &absolute(dir)?)?),
        ["import", call, dir, public, peers @ ..] => {
            let manifest = profile::import(call, &absolute(dir)?, &absolute(public)?, peers)?;
            io::stdout().lock().write_all(&manifest)
        }
        ["inspect", file] => enroll::show(&absolute(file)?, None),
        ["inspect", file, state] => enroll::show(&absolute(file)?, Some(&absolute(state)?)),
        ["enroll", file, state, pin] => {
            report(enroll::enroll(&absolute(file)?, &absolute(state)?, pin)?)
        }
        _ => Err(syntax("see linkwise pki setup --help")),
    }
}

fn ask(prompt: &str) -> io::Result<String> {
    let mut out = io::stdout().lock();
    write!(out, "{prompt} ")?;
    out.flush()?;
    let mut line = String::new();
    if io::stdin().read_line(&mut line)? == 0 {
        return Err(other("input closed, setup stopped"));
    }
    Ok(line.trim().to_owned())
}

fn directory(prompt: &str, default: &str) -> io::Result<PathBuf> {
    let base = if cfg!(windows) {
        "LOCALAPPDATA"
    } else {
        "HOME"
    };
    let suggested = std::env::var_os(base)
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .map(|p| p.join(default));
    if let Some(path) = suggested {
        let path = absolute(path.to_str().ok_or_else(|| syntax("invalid home path"))?)?;
        let input = ask(&format!("{prompt} [{}]", path.display()))?;
        if input.is_empty() {
            return Ok(path);
        }
        absolute(&input)
    } else {
        absolute(&ask(prompt)?)
    }
}

fn guided() -> io::Result<()> {
    aws_lc_rs::try_fips_mode().map_err(other)?;
    println!("Linkwise encrypted chat setup    Experimental · isolated virtual links only");
    println!("Strict chat is available. Ordinary chat stays unencrypted by default.");
    println!(
        "1  Try a local demo\n2  Create or resume a station request\n3  Import the issuer response\n4  Inspect or enroll an existing profile\nQ  Quit"
    );
    let choice = ask("Choose an action")?;
    if choice == "1" {
        return demo::run();
    }
    if choice.is_empty() || choice.eq_ignore_ascii_case("q") {
        return Ok(());
    }
    let file = match choice.as_str() {
        "2" | "3" => {
            let call = ask("Your station callsign")?.to_ascii_uppercase();
            station(&call)?;
            let dir = directory(
                "Private credential directory",
                &format!("Linkwise-{call}-credentials"),
            )?;
            let file = dir.join(format!("{call}.json"));
            if choice == "2" && !exists(&file)? {
                println!(
                    "The unencrypted PKCS#8 signing key stays in {}. Protect it and use encrypted offline backups.",
                    dir.display()
                );
                if ask("Type REQUEST to create or resume the key and public request.")? != "REQUEST"
                {
                    return Ok(());
                }
                let result = request_station(&call, &dir)?;
                println!("Confirm the request SHA-256 independently with the issuer.");
                println!("{}", result["csr_sha256"].as_str().unwrap());
                println!(
                    "Waiting for issuer. Share only {}. Return to option 3 with the public response.",
                    dir.join(format!("{call}.csr")).display()
                );
                return Ok(());
            }
            if choice == "3" {
                let public = absolute(&ask("Directory containing the issuer’s public files")?)?;
                let list = ask("Approved peer callsigns separated by spaces")?.to_ascii_uppercase();
                println!(
                    "This will validate the response for {call} and write {}. No trust is granted.",
                    file.display()
                );
                if ask("Type IMPORT to proceed.")? != "IMPORT" {
                    return Ok(());
                }
                profile::import(
                    &call,
                    &dir,
                    &public,
                    &list.split_whitespace().collect::<Vec<_>>(),
                )?;
            }
            file
        }
        "4" => absolute(&ask("Path to your private strict JSON profile")?)?,
        _ => return Err(syntax("choose 1, 2, 3, 4 or Q")),
    };
    enroll::guide(&file)
}
