//! Private supervisor protocol for one native modem attachment.
use std::{
    io::{self, BufRead, BufReader, Read, Write},
    path::{Path, PathBuf},
    sync::{Arc, Mutex},
    time::Duration,
};

use linkwise::host::{
    reservation::{Capability, HostReservation},
    session::{Identity, SessionLedger},
};
use serde::Deserialize;
use tokio::{
    sync::{oneshot, watch},
    time::Instant,
};
use uuid::Uuid;

const ADMISSION_LIMIT: u64 = 4096;
const ATTACH_TIMEOUT: Duration = Duration::from_secs(5);

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Admission {
    owner: Uuid,
    epoch: Uuid,
    capability: String,
    journal: PathBuf,
    max_duration_ms: u64,
}

impl Admission {
    fn identity(&self) -> Identity {
        Identity {
            owner: self.owner,
            epoch: self.epoch,
        }
    }

    fn validate(&self) -> io::Result<Capability> {
        if self.owner.is_nil()
            || self.epoch.is_nil()
            || self.journal.as_os_str().is_empty()
            || self.max_duration_ms == 0
            || self.capability.len() != 64
        {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid native session admission",
            ));
        }
        Capability::read_from(format!("{}\n", self.capability).as_bytes())
    }
}

/// A dedicated reader permits pipe EOF to cancel native work without leaving
/// a blocking Tokio task that could prevent process shutdown.
fn supervisor_input(
    input: impl Read + Send + 'static,
) -> (
    oneshot::Receiver<io::Result<Admission>>,
    watch::Receiver<bool>,
) {
    let (ready, admission) = oneshot::channel();
    let (stop, stopped) = watch::channel(false);
    std::thread::spawn(move || {
        let mut input = BufReader::new(input);
        let parsed = read_admission(&mut input);
        let valid = parsed.is_ok();
        if ready.send(parsed).is_err() || !valid {
            return;
        }
        // EOF, unexpected input, and pipe failure all revoke this supervisor.
        let _ = input.read(&mut [0]);
        stop.send_replace(true);
    });
    (admission, stopped)
}

fn read_admission(input: &mut impl BufRead) -> io::Result<Admission> {
    let mut line = Vec::new();
    input
        .take(ADMISSION_LIMIT + 1)
        .read_until(b'\n', &mut line)?;
    if line.len() as u64 > ADMISSION_LIMIT || line.last() != Some(&b'\n') {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "native admission must be one bounded JSON line",
        ));
    }
    let admission: Admission = serde_json::from_slice(&line).map_err(|_| {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            "invalid native session admission JSON",
        )
    })?;
    admission.validate()?;
    Ok(admission)
}

fn emit(value: &impl serde::Serialize) -> Result<(), String> {
    let mut output = io::stdout().lock();
    serde_json::to_writer(&mut output, value).map_err(|error| error.to_string())?;
    output
        .write_all(b"\n")
        .and_then(|_| output.flush())
        .map_err(|error| error.to_string())
}

pub(super) async fn serve(path: &Path) -> Result<(), String> {
    let station = super::setup::Station::load(path)?;
    let bandwidth = station
        .bandwidth
        .ok_or("Managed station requires a native bandwidth")?;
    let (admission, mut stopped) = supervisor_input(io::stdin());
    let admission = admission
        .await
        .map_err(|_| "Native supervisor input stopped")?
        .map_err(|error| error.to_string())?;
    let capability = admission.validate().map_err(|error| error.to_string())?;
    let identity = admission.identity();
    let deadline = Instant::now()
        .checked_add(Duration::from_millis(admission.max_duration_ms))
        .ok_or("Native session duration is too large")?;
    let _lease =
        super::station_lease::StationLease::acquire(&station).map_err(|error| error.to_string())?;
    let ledger = Arc::new(Mutex::new(
        SessionLedger::open(&admission.journal).map_err(|error| error.to_string())?,
    ));
    ledger
        .lock()
        .map_err(|_| "Native session ledger is poisoned")?
        .begin(identity, 4096)
        .map_err(|error| error.to_string())?;
    let result = async {
        let host = HostReservation::bind_profile(&capability, station.host_profile)
            .await
            .map_err(|error| error.to_string())?;
        let (control_port, data_port) = host.ports().map_err(|error| error.to_string())?;
        emit(&serde_json::json!({
            "owner": identity.owner,
            "epoch": identity.epoch,
            "control_port": control_port,
            "data_port": data_port,
            "physical_release_qualified": false,
        }))?;
        let attach_deadline = deadline.min(Instant::now() + ATTACH_TIMEOUT);
        let pair = tokio::select! {
            biased;
            _ = stopped.wait_for(|stop| *stop) => return Ok(()),
            _ = linkwise::signals::stop() => return Ok(()),
            result = host.accept(attach_deadline) => result.map_err(|error| error.to_string())?,
        };
        let (stop, native_stop) = watch::channel(false);
        let running = super::virtual_host::serve_native_managed(
            &station,
            path,
            bandwidth,
            pair,
            identity,
            ledger.clone(),
            native_stop,
        );
        tokio::pin!(running);
        let result = tokio::select! {
            biased;
            result = &mut running => result,
            _ = stopped.wait_for(|stop| *stop) => {
                stop.send_replace(true);
                running.await
            },
            _ = tokio::time::sleep_until(deadline) => {
                stop.send_replace(true);
                running.await
            },
            _ = linkwise::signals::stop() => {
                stop.send_replace(true);
                running.await
            },
        };
        result
    }
    .await;
    let snapshot = {
        let mut ledger = ledger
            .lock()
            .map_err(|_| "Native session ledger is poisoned")?;
        ledger.finish(identity).map_err(|error| error.to_string())?;
        ledger.snapshot()
    };
    emit(&serde_json::json!({"session_receipt": snapshot}))?;
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    fn admission() -> Vec<u8> {
        let mut line = serde_json::to_vec(&serde_json::json!({
            "owner": Uuid::new_v4(), "epoch": Uuid::new_v4(),
            "capability": "a".repeat(64), "journal": "session.json", "max_duration_ms": 60000,
        }))
        .unwrap();
        line.push(b'\n');
        line
    }

    #[test]
    fn validates_private_admission_without_accepting_extra_fields_or_unbounded_input() {
        let valid = admission();
        read_admission(&mut Cursor::new(valid.clone())).unwrap();
        let mut extra: serde_json::Value = serde_json::from_slice(&valid).unwrap();
        extra["unexpected"] = serde_json::json!(true);
        let mut line = serde_json::to_vec(&extra).unwrap();
        line.push(b'\n');
        assert!(read_admission(&mut Cursor::new(line)).is_err());
        assert!(
            read_admission(&mut Cursor::new(vec![b'x'; ADMISSION_LIMIT as usize + 1])).is_err()
        );
        assert!(read_admission(&mut Cursor::new(b"{}\n")).is_err());
    }

    #[tokio::test]
    async fn supervisor_eof_revokes_the_admitted_session() {
        let (ready, mut stop) = supervisor_input(Cursor::new(admission()));
        ready.await.unwrap().unwrap();
        tokio::time::timeout(Duration::from_secs(1), stop.wait_for(|stop| *stop))
            .await
            .unwrap()
            .unwrap();
    }
}
