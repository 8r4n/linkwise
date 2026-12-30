//! Foreground modem diagnostics, simulations, and loopback host harness.
#[path = "linkwise-modemd/bench_host.rs"]
mod bench_host;
#[cfg(feature = "audio-device")]
#[path = "linkwise-modemd/native_session.rs"]
mod native_session;
#[path = "linkwise-modemd/setup.rs"]
mod setup;
#[cfg(feature = "audio-device")]
#[path = "linkwise-modemd/station.rs"]
mod station;
#[cfg(feature = "audio-device")]
#[path = "linkwise-modemd/station_lease.rs"]
mod station_lease;
#[path = "linkwise-modemd/virtual_host.rs"]
mod virtual_host;
#[cfg(all(windows, feature = "audio-device"))]
#[path = "linkwise-modemd/windows_service.rs"]
mod windows_service;
use linkwise::modem::{
    arq::Answer,
    runtime::{
        Admission, Limits, Runtime, State,
        device::{SimulatedDevice, Transmission},
        runner::{self, Handle},
    },
};
use std::{num::NonZeroUsize, time::Duration};
use uuid::Uuid;

type Modem = Handle<SimulatedDevice>;

const USAGE: &str = "Usage: linkwise-modemd --help | --version | --host-capabilities | --audio-devices | --check-config FILE | --check-station FILE | --serve-station FILE | --serve-managed-station FILE | --reconcile-session JOURNAL OWNER EPOCH ACKNOWLEDGED DISCARDED | --simulate | --simulate-audio PROFILE | --serve-bench CALL [CONTROL_PORT DATA_PORT] | --serve-virtual-bw500 CALL PROFILE [--host-profile linkwise-v1|varac-v1 | --varac-ports COMMAND DATA] [--through-level MAX TONE_PROFILE | --rx-through-7 TONE_PROFILE] [CONTROL_PORT DATA_PORT AUDIO_PORT] | --serve-virtual-wide CALL BANDWIDTH [--through-level MAX TONE_PROFILE] [CONTROL_PORT DATA_PORT AUDIO_PORT] | --serve-managed-virtual-bw500 CALL PROFILE [--host-profile linkwise-v1|varac-v1] | --virtual-audio-device AUDIO_PORT INPUT_DEVICE OUTPUT_DEVICE";

#[tokio::main(flavor = "current_thread")]
async fn main() {
    #[cfg(all(windows, feature = "audio-device"))]
    if std::env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("--windows-service")) {
        if let Err(error) = windows_service::dispatch() {
            eprintln!("Windows service dispatcher: {error}");
            std::process::exit(1);
        }
        return;
    }
    let args: Vec<_> = std::env::args().skip(1).collect();
    if args == ["--host-capabilities"] {
        use linkwise::host::profile::HostProfile::{LinkwiseV1, VaracV1};
        let profiles = [LinkwiseV1, VaracV1].map(|profile| {
            serde_json::json!({
                "name": profile,
                "bandwidths_hz": profile.bandwidths(),
                "chat_listen_alias": profile == VaracV1,
                "companion_callsign": profile == VaracV1,
                "listen_cq": false,
                "live_kiss_endpoint": false,
                "stock_varac_qualified": false,
            })
        });
        println!(
            "{}",
            serde_json::json!({
                "schema_version": 1,
                "default": LinkwiseV1,
                "profiles": profiles,
                "native_audio_build": cfg!(feature="audio-device"),
                "receive_only": "diagnostic_json",
            })
        );
        return;
    }
    if args == ["--help"] || args == ["-h"] {
        println!(
            "{USAGE}\n\n--host-capabilities lists static modem host features as JSON without opening devices.\n--audio-devices lists native input and output names.\n--check-config validates the station settings and any configured profile.\n--check-station checks audio input, output format, and local port availability.\n--serve-station runs the configured native modem or receive diagnostics.\n--serve-managed-station admits one supervisor-owned native session from a private stdin JSON line.\n--reconcile-session records acknowledged or discarded bytes for a previous native session.\n--simulate and --simulate-audio run local modem simulations.\n--serve-bench serves a simulated echo peer over local TCP.\n--serve-virtual-bw500 and --serve-virtual-wide use a loopback waveform cable.\n--host-profile selects the virtual BW500 host (default linkwise-v1). --varac-ports adds an exclusive alternate varac-v1 endpoint.\n--through-level enables bidirectional negotiated DATA on the virtual cable (4–13 at 500 Hz, 4–14 at 2300/2750 Hz). --rx-through-7 selects the BW500 ceiling of 7.\n--serve-managed-virtual-bw500 accepts one capability-bound loopback association.\n--virtual-audio-device attaches isolated audio devices to that cable (audio-device build)."
        );
        return;
    }
    if let [mode, path] = args.as_slice()
        && mode == "--serve-managed-station"
    {
        #[cfg(feature = "audio-device")]
        let result = native_session::serve(std::path::Path::new(path)).await;
        #[cfg(not(feature = "audio-device"))]
        let result: Result<(), &str> = {
            let _ = path;
            Err("Use a Linkwise build with the audio-device feature")
        };
        if let Err(error) = result {
            eprintln!("Managed native session failed: {error}");
            std::process::exit(1);
        }
        return;
    }
    if let [mode, journal, owner, epoch, acknowledged, discarded] = args.as_slice()
        && mode == "--reconcile-session"
    {
        if let Err(error) = reconcile_session(journal, owner, epoch, acknowledged, discarded) {
            eprintln!("Session reconciliation failed: {error}");
            std::process::exit(1);
        }
        return;
    }
    if let [mode, path] = args.as_slice()
        && mode == "--serve-station"
    {
        #[cfg(feature = "audio-device")]
        let result = station::serve(
            std::path::Path::new(path),
            std::future::pending(),
            || Ok(()),
        )
        .await;
        #[cfg(not(feature = "audio-device"))]
        let result: Result<(), &str> = {
            let _ = path;
            Err("Use a Linkwise build with the audio-device feature")
        };
        if let Err(error) = result {
            eprintln!("Station service failed: {error}");
            std::process::exit(1);
        }
        return;
    }
    let setup_result = match args.as_slice() {
        [mode] if mode == "--version" || mode == "-V" => {
            println!("linkwise-modemd {}", env!("CARGO_PKG_VERSION"));
            return;
        }
        [mode] if mode == "--audio-devices" => Some(setup::list_audio_devices()),
        [mode, file] if mode == "--check-config" => Some(setup::check_config(file)),
        [mode, file] if mode == "--check-station" => Some(setup::check_station(file).await),
        _ => None,
    };
    if let Some(result) = setup_result {
        if let Err(error) = result {
            eprintln!("Setup check failed: {error}");
            std::process::exit(1);
        }
        return;
    }
    if let [mode, path] = args.as_slice()
        && mode == "--simulate-audio"
    {
        if let Err(error) = simulate_audio(path) {
            eprintln!("Audio simulation failed: {error}");
            std::process::exit(1);
        }
        return;
    }
    #[cfg(feature = "audio-device")]
    if args
        .first()
        .is_some_and(|arg| arg == "--virtual-audio-device")
    {
        if let Err(error) = virtual_host::bridge(&args[1..]).await {
            eprintln!("Virtual audio device failed: {error}");
            std::process::exit(1);
        }
        return;
    }
    if let [mode, call, profile, options @ ..] = args.as_slice()
        && mode == "--serve-managed-virtual-bw500"
    {
        if let Err(error) =
            virtual_host::serve_managed(call, std::path::Path::new(profile), options).await
        {
            eprintln!("Managed virtual modem failed: {error}");
            std::process::exit(1);
        }
        return;
    }
    if args.first().is_some_and(|arg| {
        matches!(
            arg.as_str(),
            "--serve-virtual-bw500" | "--serve-virtual-wide"
        )
    }) {
        if let Err(error) = virtual_host::serve(&args[1..], args[0] == "--serve-virtual-wide").await
        {
            eprintln!("Virtual modem host failed: {error}");
            std::process::exit(1);
        }
        return;
    }
    if args.first().is_some_and(|arg| arg == "--serve-bench") {
        if let Err(error) = bench_host::serve(&args[1..]).await {
            eprintln!("Bench host failed: {error}");
            std::process::exit(1);
        }
        return;
    }
    if args != ["--simulate"] {
        eprintln!("{USAGE}");
        std::process::exit(2);
    }
    if let Err(error) = simulate().await {
        eprintln!("Simulation failed: {error}");
        std::process::exit(1);
    }
}

fn reconcile_session(
    path: &str,
    owner: &str,
    epoch: &str,
    acknowledged: &str,
    discarded: &str,
) -> Result<(), Box<dyn std::error::Error>> {
    use linkwise::host::session::{Identity, SessionLedger};
    let identity = Identity {
        owner: owner.parse()?,
        epoch: epoch.parse()?,
    };
    let mut ledger = SessionLedger::open(std::path::Path::new(path))?;
    ledger.reconcile(identity, acknowledged.parse()?, discarded.parse()?)?;
    println!("{}", serde_json::to_string(&ledger.snapshot())?);
    Ok(())
}

async fn drain(modem: &Modem) -> Result<(), String> {
    while modem
        .pop_event()
        .await
        .map_err(|e| format!("{e:?}"))?
        .is_some()
    {}
    Ok(())
}

async fn complete(
    modem: &Modem,
) -> Result<(linkwise::modem::runtime::TransmissionId, Transmission), String> {
    let tx = modem
        .complete_simulated_transmission()
        .await
        .map_err(|e| format!("{e:?}"))?
        .map_err(|e| format!("{e:?}"))?
        .ok_or("no pending transmission")?;
    drain(modem).await?;
    Ok(tx)
}

async fn simulate() -> Result<(), String> {
    let limits = Limits {
        answer_timeout: Duration::from_millis(100),
        ..Limits::default()
    };
    let pair = SimulatedPair::connect(limits, "W9SSJ", "W1AW").await?;
    let caller = &pair.caller;
    let a = pair.caller_session;
    let owner = pair.owner;
    let bytes: Vec<u8> = (0..=255).collect();
    caller
        .enqueue(owner, a, &bytes)
        .await
        .map_err(|e| format!("{e:?}"))?
        .map_err(|e| format!("{e:?}"))?;
    let (_, Transmission::Data(received)) = complete(caller).await? else {
        return Err("expected DATA intent".into());
    };
    if bytes != received {
        return Err("binary payload mismatch".into());
    }
    // The bench peer accepts this intent but deliberately drops its first
    // answer. This is synthetic evidence, not a wire reply decoder.
    // Wait for the runner's own timer to publish the query transmission.
    tokio::time::timeout(Duration::from_secs(2), async {
        loop {
            if let Some(linkwise::modem::runtime::Event::Transmitting(_)) =
                caller.pop_event().await.map_err(|e| format!("{e:?}"))?
            {
                return Ok::<(), String>(());
            }
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    })
    .await
    .map_err(|_| "runner did not schedule a state query")??;
    let (query, Transmission::StateQuery) = complete(caller).await? else {
        return Err("missing answer did not produce a state query".into());
    };
    caller
        .answer(query, Answer::Delivered)
        .await
        .map_err(|e| format!("{e:?}"))?
        .map_err(|e| format!("{e:?}"))?;
    let snapshot = caller.snapshot().await.map_err(|e| format!("{e:?}"))?;
    if !snapshot.bytes.balanced()
        || snapshot.bytes.acknowledged != 256
        || snapshot.bytes.transmit_attempts != 1
    {
        return Err("byte accounting failed".into());
    }
    println!(
        "SIMULATION ONLY: two-role establishment; 256 binary bytes; lost answer recovered by state query."
    );
    println!("{snapshot:#?}");
    pair.close().await
}

struct SimulatedPair {
    caller: Modem,
    responder: Modem,
    owner: Uuid,
    caller_session: Uuid,
    responder_session: Uuid,
    caller_task: tokio::task::JoinHandle<Runtime<SimulatedDevice>>,
    responder_task: tokio::task::JoinHandle<Runtime<SimulatedDevice>>,
}

impl SimulatedPair {
    async fn connect(limits: Limits, local: &str, remote: &str) -> Result<Self, String> {
        let owner = Uuid::new_v4();
        let capacity = NonZeroUsize::new(8).unwrap();
        let (caller, caller_task) = runner::spawn(limits, SimulatedDevice::default(), capacity)
            .map_err(|e| format!("{e:?}"))?;
        let (responder, responder_task) =
            runner::spawn(limits, SimulatedDevice::default(), capacity)
                .map_err(|e| format!("{e:?}"))?;
        let admission = |local: &str, remote: Option<&str>| Admission {
            owner,
            operation: Uuid::new_v4(),
            local_call: local.into(),
            remote_call: remote.map(str::to_owned),
            lease_expires: Duration::from_secs(60),
        };
        let a = caller
            .begin(admission(local, Some(remote)))
            .await
            .map_err(|e| format!("{e:?}"))?
            .map_err(|e| format!("{e:?}"))?;
        let b = responder
            .begin(admission(remote, None))
            .await
            .map_err(|e| format!("{e:?}"))?
            .map_err(|e| format!("{e:?}"))?;
        for caller_turn in [true, false, true, false, true] {
            let (from, to, session) = if caller_turn {
                (&caller, &responder, b)
            } else {
                (&responder, &caller, a)
            };
            let (_, Transmission::Establishment(burst)) = complete(from).await? else {
                return Err("expected establishment burst".into());
            };
            to.receive_handshake(session, burst)
                .await
                .map_err(|e| format!("{e:?}"))?
                .map_err(|e| format!("{e:?}"))?;
            drain(to).await?;
        }
        if caller.snapshot().await.map_err(|e| format!("{e:?}"))?.state != State::Connected
            || responder
                .snapshot()
                .await
                .map_err(|e| format!("{e:?}"))?
                .state
                != State::Connected
        {
            return Err("establishment did not complete".into());
        }

        Ok(Self {
            caller,
            responder,
            owner,
            caller_session: a,
            responder_session: b,
            caller_task,
            responder_task,
        })
    }

    async fn close(self) -> Result<(), String> {
        self.close_with(true).await
    }

    async fn detach(self) -> Result<(), String> {
        self.close_with(false).await
    }

    async fn close_with(self, discard: bool) -> Result<(), String> {
        let Self {
            caller,
            responder,
            owner,
            caller_session,
            responder_session,
            caller_task,
            responder_task,
        } = self;
        let (a, b) = if discard {
            (
                caller.abort(owner, caller_session).await,
                responder.abort(owner, responder_session).await,
            )
        } else {
            (
                caller.detach(owner, caller_session).await,
                responder.detach(owner, responder_session).await,
            )
        };
        drop((caller, responder));
        let (caller, responder) = tokio::join!(caller_task, responder_task);
        for runtime in [caller, responder] {
            let runtime = runtime.map_err(|e| e.to_string())?;
            if runtime.snapshot().release_pending {
                return Err("simulated release still pending".into());
            }
        }
        for result in [a, b] {
            result
                .map_err(|e| format!("{e:?}"))?
                .map_err(|e| format!("{e:?}"))?;
        }
        Ok(())
    }
}

fn simulate_audio(path: &str) -> Result<(), String> {
    use linkwise::modem::{bw500_waveform::Waveform, runtime::audio_loopback};
    let profile = std::fs::read_to_string(path).map_err(|e| format!("{path}: {e}"))?;
    let waveform = Waveform::from_json(&profile)?;
    let outgoing: Vec<u8> = (0..79).map(|n| (n * 19) as u8).collect();
    let incoming: Vec<u8> = (0..70).map(|n| (255 - n * 11) as u8).collect();
    let report = audio_loopback::run(&waveform, &outgoing, &incoming)?;
    println!(
        "BW500 AUDIO BENCH: {} bytes to responder, {} bytes to caller. DATA attempts {} / {}, {} queries, {} duplicate deliveries suppressed.",
        report.responder_received.len(),
        report.caller_received.len(),
        report.caller_data_attempts,
        report.responder_data_attempts,
        report.state_queries,
        report.duplicate_frames
    );
    Ok(())
}
