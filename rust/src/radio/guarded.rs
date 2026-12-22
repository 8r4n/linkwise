//! One locally approved BW500 burst through a separate watchdog controller.
//! The controller owns the two physical outputs. There is no CAT key-up fallback.
use super::*;
use crate::modem::bw500::{self, Frame, Level};
use chrono::Utc;
use rustix::{fs::OFlags, termios};
use std::{
    fs::{File, OpenOptions},
    io::{Read, Write},
    os::unix::fs::{FileTypeExt, MetadataExt, OpenOptionsExt},
    process::Stdio,
    sync::atomic::{AtomicBool, Ordering},
};
use tokio::{
    io::unix::AsyncFd,
    time::{Instant, sleep},
};

const PROFILE: &str = "/etc/linkwise/guarded-ptt.json";
const LATCH: &str = "/var/lib/linkwise/ptt.lockout";
const OK: u8 = 1;
const READY: u8 = 2;
const DRIVE: u8 = 4;
const PTT: u8 = 8;
const RF: u8 = 16;
const TRIP: u8 = 32;
const QUIET: u8 = 64;
const SEEN: u8 = 128;
const HARD_MS: u64 = 6200;
const MARGIN: u64 = 7500;

fn deny(reason: &str) -> RadioError {
    RadioError::PolicyDenied(reason.into())
}
fn unavailable(e: impl std::fmt::Display) -> RadioError {
    RadioError::Unavailable(e.to_string())
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Profile {
    controller: String,
    frame_id: String,
    from_ms: i64,
    until_ms: i64,
    max_power_fraction: f64,
    audio_scale: f32,
    qualification_id: String,
    authorization_id: String,
}

impl Profile {
    fn validate(&self) -> Result<(), RadioError> {
        let id = self.frame_id.as_bytes();
        let suffix = self
            .controller
            .strip_prefix("/dev/serial/by-id/usb-Linkwise_RF_Guard_");
        if !suffix.is_some_and(|v| !v.is_empty() && !v.contains('/'))
            || id.len() != 9
            || id[0] != b'H'
            || !id[1..].iter().all(u8::is_ascii_hexdigit)
            || self.qualification_id.trim().is_empty()
            || self.authorization_id.trim().is_empty()
            || !(10000..=60000).contains(&self.until_ms.saturating_sub(self.from_ms))
            || !(self.audio_scale > 0. && self.audio_scale <= 1.)
            || !(self.max_power_fraction > 0. && self.max_power_fraction <= 1.)
        {
            return Err(deny("invalid guarded station profile"));
        }
        Ok(())
    }
}

// A single transaction at a time. No buffering of future watchdog heartbeats.
#[async_trait]
trait Link: Send + Sync {
    async fn exchange(&self, command: u8) -> Result<u8, RadioError>;
}

struct Serial(AsyncFd<File>);

fn crc(b: &[u8]) -> u16 {
    let mut v = 0xffffu16;
    for &byte in b {
        v ^= (byte as u16) << 8;
        for _ in 0..8 {
            v = if v & 0x8000 != 0 {
                (v << 1) ^ 0x1021
            } else {
                v << 1
            };
        }
    }
    v
}

fn packet(op: u8, nonce: [u8; 4]) -> [u8; 10] {
    let mut b = [b'L', b'W', 1, op, 0, 0, 0, 0, 0, 0];
    b[4..8].copy_from_slice(&nonce);
    let sum = crc(&b[..8]);
    b[8..].copy_from_slice(&sum.to_le_bytes());
    b
}

fn verify(frame: &[u8; 10], nonce: [u8; 4]) -> Result<u8, RadioError> {
    if frame[..3] != *b"LR\x01"
        || frame[4..8] != nonce
        || frame[8..] != crc(&frame[..8]).to_le_bytes()
    {
        return Err(RadioError::Protocol("stale or damaged guard reply".into()));
    }
    Ok(frame[3])
}

impl Serial {
    fn open(path: &str) -> Result<Self, RadioError> {
        let file = OpenOptions::new()
            .read(true)
            .write(true)
            .custom_flags((OFlags::NOCTTY | OFlags::NONBLOCK).bits() as i32)
            .open(path)
            .map_err(unavailable)?;
        if !file
            .metadata()
            .map_err(unavailable)?
            .file_type()
            .is_char_device()
        {
            return Err(deny("guard must be a dedicated tty"));
        }
        fs2::FileExt::try_lock_exclusive(&file).map_err(unavailable)?;
        termios::ioctl_tiocexcl(&file).map_err(unavailable)?;
        let mut attr = termios::tcgetattr(&file).map_err(unavailable)?;
        attr.make_raw();
        attr.control_modes
            .remove(termios::ControlModes::CRTSCTS | termios::ControlModes::CSTOPB);
        attr.control_modes
            .insert(termios::ControlModes::CLOCAL | termios::ControlModes::CREAD);
        attr.set_speed(38400).map_err(unavailable)?;
        termios::tcsetattr(&file, termios::OptionalActions::Now, &attr).map_err(unavailable)?;
        termios::tcflush(&file, termios::QueueSelector::IOFlush).map_err(unavailable)?;
        // SAFETY: AsyncFd owns this File exclusively. Its descriptor is never replaced
        // or closed while registered, including on cancellation.
        Ok(Self(
            unsafe { AsyncFd::register(file) }.map_err(unavailable)?,
        ))
    }
}

#[async_trait]
impl Link for Serial {
    async fn exchange(&self, command: u8) -> Result<u8, RadioError> {
        let nonce = Uuid::new_v4().as_bytes()[..4].try_into().unwrap();
        let request = packet(command, nonce);
        let written = self
            .0
            .async_io(tokio::io::Interest::WRITABLE, |mut f| f.write(&request))
            .await
            .map_err(unavailable)?;
        if written != request.len() {
            return Err(unavailable("short guard command"));
        }
        let mut frame = [0; 10];
        let mut pos = 0;
        while pos < frame.len() {
            let n = self
                .0
                .async_io(tokio::io::Interest::READABLE, |mut f| {
                    f.read(&mut frame[pos..])
                })
                .await
                .map_err(unavailable)?;
            if n == 0 {
                return Err(unavailable("guard disconnected"));
            }
            pos += n;
        }
        verify(&frame, nonce)
    }
}

enum Phase {
    Available,
    Issued(String, Instant),
    Spent,
}

/// A single exclusive station session. Every new session needs local recovery.
pub struct Guarded {
    link: Mutex<Box<dyn Link>>,
    profile: Profile,
    radio: RigctldRadio,
    id: String,
    phase: Mutex<Phase>,
    stopped: AtomicBool,
    end: Instant,
}

impl Guarded {
    pub fn open() -> Result<Self, RadioError> {
        if env::var_os("LINKWISE_OLM_CONFIG").is_some()
            || env::var_os("LINKWISE_RADIO_WRITES").is_some()
        {
            return Err(deny(
                "guard requires exclusive control and read-only rigctld",
            ));
        }
        let file = OpenOptions::new()
            .read(true)
            .custom_flags(OFlags::NOFOLLOW.bits() as i32)
            .open(PROFILE)
            .map_err(|e| unavailable(format!("{PROFILE}: {e}")))?;
        let meta = file.metadata().map_err(unavailable)?;
        if !meta.is_file() || meta.uid() != 0 || meta.mode() & 0o022 != 0 || meta.len() > 4096 {
            return Err(deny("untrusted guarded profile"));
        }
        let profile: Profile = serde_json::from_reader(file).map_err(unavailable)?;
        profile.validate()?;
        let remaining = profile
            .until_ms
            .saturating_sub(Utc::now().timestamp_millis());
        if remaining < MARGIN as i64
            || remaining > 60000
            || std::path::Path::new(LATCH)
                .try_exists()
                .map_err(unavailable)?
        {
            return Err(deny("expired, premature or locked-out session"));
        }
        let link = Serial::open(&profile.controller)?;
        let mut radio = RigctldRadio::from_env();
        radio.address = "127.0.0.1:4532".into();
        radio.writes_enabled = false;
        Ok(Self {
            link: Mutex::new(Box::new(link)),
            profile,
            radio,
            id: Uuid::new_v4().to_string(),
            phase: Mutex::new(Phase::Available),
            stopped: AtomicBool::new(false),
            end: Instant::now() + Duration::from_millis(remaining as u64),
        })
    }

    fn remaining(&self) -> u64 {
        let now = Utc::now().timestamp_millis();
        if now < self.profile.from_ms || self.stopped.load(Ordering::SeqCst) {
            return 0;
        }
        (self
            .end
            .saturating_duration_since(Instant::now())
            .as_millis() as u64)
            .min(self.profile.until_ms.saturating_sub(now).max(0) as u64)
    }

    async fn command(&self, cmd: u8) -> Result<u8, RadioError> {
        let link = self.link.lock().await;
        if cmd == b'K' && self.remaining() < MARGIN {
            return Err(deny("outside transmit window"));
        }
        if cmd == b'H' && self.remaining() == 0 {
            return Err(deny("release already requested"));
        }
        let response = timeout(Duration::from_millis(80), link.exchange(cmd))
            .await
            .unwrap_or_else(|_| Err(unavailable("guard timeout")));
        if response.is_err() {
            self.stopped.store(true, Ordering::SeqCst);
        }
        response
    }

    async fn check_cat(&self, receiving: bool) -> Result<(), RadioError> {
        let check = async {
            let state = self.radio.state().await?;
            if (receiving && state.ptt_asserted == Some(true))
                || state.frequency_hz != Some(7_098_500)
                || state.mode.as_deref() != Some("USB")
                || !matches!(state.rf_power_fraction,Some(x) if x>0. && x<=self.profile.max_power_fraction)
                || !matches!(
                    self.radio.control("split_vfo").await?,
                    ControlValue::SplitVfo { enabled: false, .. }
                )
                || self.radio.control("xit_hz").await? != ControlValue::SignedHertz(0)
            {
                return Err(deny("CAT state outside commissioned profile"));
            }
            Ok(())
        };
        timeout(Duration::from_millis(800), check)
            .await
            .map_err(|_| unavailable("stale CAT verification"))??;
        Ok(())
    }

    async fn ready(&self) -> Result<(), RadioError> {
        self.check_cat(true).await?;
        if self.command(b'?').await? != OK | READY | QUIET || self.remaining() < MARGIN {
            return Err(deny("hardware not armed, not quiet or outside window"));
        }
        Ok(())
    }

    async fn release(&self, action: PttAction) -> Result<PttObservation, RadioError> {
        self.stopped.store(true, Ordering::SeqCst);
        let mut flags = self
            .command(b'S')
            .await
            .map_err(|e| unavailable(format!("RF release unconfirmed, locked out: {e}")))?;
        let until = Instant::now() + Duration::from_millis(800);
        while Instant::now() < until && flags & (OK | QUIET | PTT | RF | DRIVE) != OK | QUIET {
            sleep(Duration::from_millis(25)).await;
            flags = self
                .command(b'?')
                .await
                .map_err(|e| unavailable(format!("RF release unconfirmed, locked out: {e}")))?;
        }
        let quiet = flags & (OK | QUIET | PTT | RF | DRIVE) == OK | QUIET;
        Ok(PttObservation {
            requested_action: action,
            observed_ptt_asserted: (flags & OK != 0).then_some(flags & PTT != 0),
            release_confirmed: quiet,
            observed_at_utc: Utc::now().to_rfc3339(),
            rf: Some(RfEvidence {
                ptt_seen: flags & SEEN != 0,
                rf_seen: flags & SEEN != 0,
                quiet_ms: if quiet { 300 } else { 0 },
                interlock_tripped: flags & TRIP != 0,
            }),
        })
    }
}

impl Guarded {
    fn waveform(&self) -> Result<Vec<u8>, RadioError> {
        let frame = Frame {
            payload: self.profile.frame_id.as_bytes().to_vec(),
            control: 153,
        };
        let samples =
            bw500::synthesize(Level::One, &[frame]).ok_or_else(|| deny("invalid BW500 frame"))?;
        if samples.len() != 258048 || !samples.iter().all(|v| v.is_finite() && v.abs() <= 1.) {
            return Err(deny("unexpected BW500 samples"));
        }
        Ok(samples
            .into_iter()
            .flat_map(|x| ((x * self.profile.audio_scale * 32767.).round() as i16).to_le_bytes())
            .collect())
    }

    async fn play(pcm: &[u8]) -> Result<(), RadioError> {
        let mut child = tokio::process::Command::new("/usr/bin/aplay")
            .env_clear()
            .args([
                "-q",
                "--fatal-errors",
                "-D",
                "hw:CARD=CODEC,DEV=0",
                "-t",
                "raw",
                "-f",
                "S16_LE",
                "-c",
                "1",
                "-r",
                "48000",
            ])
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .kill_on_drop(true)
            .spawn()
            .map_err(unavailable)?;
        let mut input = child
            .stdin
            .take()
            .ok_or_else(|| unavailable("audio pipe unavailable"))?;
        input.write_all(pcm).await.map_err(unavailable)?;
        drop(input);
        if !child.wait().await.map_err(unavailable)?.success() {
            return Err(unavailable("audio failure"));
        }
        Ok(())
    }

    async fn drive(
        &self,
        playback: impl std::future::Future<Output = Result<(), RadioError>>,
    ) -> Result<(), RadioError> {
        let check = |flags: u8| {
            if flags & (OK | TRIP | DRIVE | READY | QUIET) != OK | DRIVE {
                return Err(deny("controller tripped or output missing"));
            }
            Ok(())
        };
        let mut flags = self.command(b'K').await?;
        check(flags)?;
        let started = Instant::now();
        while flags & PTT == 0 {
            if started.elapsed() >= Duration::from_millis(150) {
                return Err(deny("no independent PTT feedback"));
            }
            sleep(Duration::from_millis(15)).await;
            flags = self.command(b'H').await?;
            check(flags)?;
        }
        if flags & (RF | SEEN) != 0 {
            return Err(deny("unexpected RF before playback"));
        }
        let start = Instant::now();
        tokio::pin!(playback);
        loop {
            tokio::select! {
                result=&mut playback => {
                    result?;
                    if start.elapsed()<Duration::from_millis(5300) || flags&SEEN==0 {
                        return Err(deny("short playback or no RF observed"));
                    }
                    return Ok(());
                }
                _=sleep(Duration::from_millis(35)) => {
                    flags=self.command(b'H').await?;
                    check(flags)?;
                    if flags&PTT==0 || (start.elapsed()>Duration::from_millis(500) && flags&SEEN==0) {
                        return Err(deny("PTT or RF feedback missing"));
                    }
                }
            }
        }
    }

    async fn burst(
        &self,
        playback: impl std::future::Future<Output = Result<(), RadioError>>,
    ) -> Result<PttObservation, RadioError> {
        let outcome = timeout(Duration::from_millis(6000), self.drive(playback)).await;
        // No lock held across playback. Explicit release and controller timeout
        // can interrupt it. A cancelled future also stops sending heartbeats.
        let release = self.release(PttAction::KeyUp).await?;
        if !release.release_confirmed {
            return Err(RadioError::ReadbackMismatch(
                "RF release unconfirmed; locked out".into(),
            ));
        }
        outcome.map_err(|_| deny("burst timeout; release observed"))??;
        if !release
            .rf
            .as_ref()
            .is_some_and(|r| r.rf_seen && !r.interlock_tripped)
        {
            return Err(deny("guard fault or missing RF history; locked out"));
        }
        Ok(release)
    }

    fn latch(&self) -> Result<(), RadioError> {
        let mut file = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(LATCH)
            .map_err(unavailable)?;
        writeln!(
            file,
            "{} {} {} {}",
            self.id,
            self.profile.frame_id,
            self.profile.qualification_id,
            self.profile.authorization_id
        )
        .map_err(unavailable)?;
        file.sync_all().map_err(unavailable)?;
        File::open("/var/lib/linkwise")
            .and_then(|dir| dir.sync_all())
            .map_err(unavailable)
    }
}

#[async_trait]
impl RadioControlPort for Guarded {
    async fn capabilities(&self) -> Result<RadioCapabilities, RadioError> {
        let mut caps = self.radio.capabilities().await?;
        for c in &mut caps.controls {
            c.writable = false;
        }
        Ok(caps)
    }
    async fn state(&self) -> Result<RadioState, RadioError> {
        let mut state = self.radio.state().await?;
        if let ControlValue::PttState(value) = self.control("ptt").await? {
            state.ptt_asserted = Some(value);
            state.field_error_codes.remove("ptt");
            state.field_errors.remove("ptt");
        }
        Ok(state)
    }
    async fn control(&self, id: &str) -> Result<ControlValue, RadioError> {
        if id == "ptt" {
            let flags = self.command(b'?').await?;
            if flags & OK == 0 {
                return Err(unavailable("invalid guard feedback"));
            }
            Ok(ControlValue::PttState(flags & PTT != 0))
        } else {
            self.radio.control(id).await
        }
    }
    async fn set_control(
        &self,
        _: &str,
        _: ControlValue,
        _: Option<u64>,
    ) -> Result<RadioState, RadioError> {
        Err(deny("fixed guarded configuration"))
    }

    async fn guard_status(&self) -> Result<Option<GuardStatus>, RadioError> {
        let flags = self.command(b'?').await?;
        if flags & OK == 0 {
            return Err(unavailable("safety chain or sensor fault"));
        }
        let remaining = self.remaining();
        let available = matches!(*self.phase.lock().await, Phase::Available);
        Ok(Some(GuardStatus {
            session_id: self.id.clone(),
            state_revision: 0,
            watchdog_active: flags & TRIP == 0,
            armed: available && remaining >= MARGIN && flags == OK | READY | QUIET,
            ptt_asserted: flags & PTT != 0,
            rf_present: flags & RF != 0,
            tripped: flags & TRIP != 0,
            frame_id: self.profile.frame_id.clone(),
            remaining_ms: remaining,
        }))
    }

    async fn issue_bench_permit(
        &self,
        session: &str,
        revision: u64,
    ) -> Result<BenchPermit, RadioError> {
        let mut phase = self.phase.lock().await;
        if !matches!(*phase, Phase::Available) || session != self.id || revision != 0 {
            return Err(deny("session missing, changed or already used"));
        }
        self.ready().await?;
        self.latch()?;
        let permit = Uuid::new_v4().to_string();
        let valid = 3000.min(self.remaining().saturating_sub(MARGIN));
        if valid == 0 {
            return Err(deny("lease expired"));
        }
        *phase = Phase::Issued(
            permit.clone(),
            Instant::now() + Duration::from_millis(valid),
        );
        Ok(BenchPermit {
            session_id: self.id.clone(),
            transmit_permit_id: permit,
            valid_for_ms: valid,
            max_key_up_ms: HARD_MS,
        })
    }

    async fn request_ptt(&self, req: PttRequest) -> Result<PttObservation, RadioError> {
        if req.action == PttAction::KeyDown {
            return self.release(req.action).await;
        }
        let expires = {
            let mut phase = self.phase.lock().await;
            let expires = match &*phase {
                Phase::Issued(id, end)
                    if req.session_id.as_ref() == Some(&self.id)
                        && req.transmit_permit_id.as_ref() == Some(id)
                        && Instant::now() < *end =>
                {
                    *end
                }
                _ => return Err(deny("absent, expired or spent permit")),
            };
            *phase = Phase::Spent;
            expires
        };
        let pcm = self.waveform()?;
        self.ready().await?;
        if Instant::now() >= expires {
            return Err(deny("permit expired during checks"));
        }
        self.burst(async {
            let monitor = async {
                loop {
                    sleep(Duration::from_millis(200)).await;
                    self.check_cat(false).await?;
                }
            };
            tokio::select! {
                result=Self::play(&pcm)=>result,
                result=monitor=>result,
            }
        })
        .await
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::AtomicUsize;

    #[derive(Default)]
    struct Board {
        stop: AtomicBool,
        keys: AtomicUsize,
        stuck: bool,
        no_rf: bool,
        lost: bool,
    }

    #[async_trait]
    impl Link for Arc<Board> {
        async fn exchange(&self, cmd: u8) -> Result<u8, RadioError> {
            if self.lost {
                return std::future::pending().await;
            }
            if cmd == b'S' {
                self.stop.store(true, Ordering::SeqCst);
            }
            if self.stop.load(Ordering::SeqCst) {
                return Ok(if self.stuck {
                    OK | RF
                } else {
                    OK | QUIET | SEEN
                });
            }
            Ok(match cmd {
                b'K' => {
                    self.keys.fetch_add(1, Ordering::SeqCst);
                    OK | DRIVE | PTT
                }
                b'H' if self.no_rf => OK | DRIVE | PTT,
                b'H' => OK | DRIVE | PTT | RF | SEEN,
                b'?' => OK | READY | QUIET,
                _ => panic!("invalid command"),
            })
        }
    }

    fn fixture(board: Board) -> (Arc<Board>, Guarded) {
        let board = Arc::new(board);
        let now = Utc::now().timestamp_millis();
        let guard = Guarded {
            link: Mutex::new(Box::new(board.clone())),
            radio: RigctldRadio::from_env(),
            id: "local".into(),
            phase: Mutex::new(Phase::Available),
            stopped: AtomicBool::new(false),
            end: Instant::now() + Duration::from_secs(30),
            profile: Profile {
                controller: "/dev/serial/by-id/usb-Linkwise_RF_Guard_fixture".into(),
                frame_id: "H12345678".into(),
                from_ms: now - 1000,
                until_ms: now + 30000,
                max_power_fraction: 0.05,
                audio_scale: 0.1,
                qualification_id: "fixture".into(),
                authorization_id: "fixture".into(),
            },
        };
        (board, guard)
    }

    async fn frame() -> Result<(), RadioError> {
        sleep(Duration::from_millis(5376)).await;
        Ok(())
    }

    #[test]
    fn rejects_stale_damaged_and_echoed_frames() {
        let nonce = [4, 5, 6, 7];
        let mut reply = packet(b'?', nonce);
        assert!(verify(&reply, nonce).is_err());
        reply[1] = b'R';
        reply[3] = OK | READY | QUIET;
        let sum = crc(&reply[..8]);
        reply[8..].copy_from_slice(&sum.to_le_bytes());
        assert_eq!(verify(&reply, nonce).unwrap(), OK | READY | QUIET);
        assert!(verify(&reply, [1; 4]).is_err());
        for i in 0..10 {
            let mut broken = reply;
            broken[i] ^= 1;
            assert!(verify(&broken, nonce).is_err());
        }
    }

    #[tokio::test(start_paused = true)]
    async fn single_frame_and_release() {
        let (board, g) = fixture(Board::default());
        g.profile.validate().unwrap();
        assert_eq!(g.waveform().unwrap().len(), 516096);
        let receipt = g.burst(frame()).await.unwrap();
        assert!(receipt.release_confirmed && receipt.rf.unwrap().rf_seen);
        assert!(g.burst(frame()).await.is_err());
        assert_eq!(board.keys.load(Ordering::SeqCst), 1);
    }

    #[tokio::test(start_paused = true)]
    async fn cannot_turn_stuck_rf_into_success() {
        let (_, g) = fixture(Board {
            stuck: true,
            ..Board::default()
        });
        assert!(matches!(
            g.burst(frame()).await,
            Err(RadioError::ReadbackMismatch(_))
        ));
        assert!(
            !g.release(PttAction::KeyDown)
                .await
                .unwrap()
                .release_confirmed
        );
    }

    #[tokio::test(start_paused = true)]
    async fn no_rf_short_audio_and_stalls_stop() {
        for fault in 0..3 {
            let (board, g) = fixture(Board {
                no_rf: fault == 0,
                ..Board::default()
            });
            let result = g
                .burst(async {
                    match fault {
                        0 => frame().await,
                        1 => Ok(()),
                        _ => std::future::pending().await,
                    }
                })
                .await;
            assert!(result.is_err());
            assert!(board.stop.load(Ordering::SeqCst));
        }
    }

    #[tokio::test(start_paused = true)]
    async fn explicit_stop_preempts_audio() {
        let (board, g) = fixture(Board::default());
        let (burst, stop) = tokio::join!(g.burst(frame()), async {
            sleep(Duration::from_millis(250)).await;
            g.release(PttAction::KeyDown).await
        });
        assert!(burst.is_err() && stop.unwrap().release_confirmed);
        assert_eq!(board.keys.load(Ordering::SeqCst), 1);
    }

    #[tokio::test(start_paused = true)]
    async fn sensor_timeout_is_unknown() {
        let (_, g) = fixture(Board {
            lost: true,
            ..Board::default()
        });
        assert!(g.guard_status().await.is_err());
        assert!(g.release(PttAction::KeyDown).await.is_err());
        assert_eq!(g.remaining(), 0);
    }

    #[tokio::test(start_paused = true)]
    async fn invalid_profile_and_expired_permit_never_key() {
        let (board, mut g) = fixture(Board::default());
        g.profile.controller = "/dev/ttyUSB0".into();
        assert!(g.profile.validate().is_err());
        *g.phase.lock().await = Phase::Issued("old".into(), Instant::now());
        assert!(
            g.request_ptt(PttRequest {
                session_id: Some(g.id.clone()),
                transmit_permit_id: Some("old".into()),
                action: PttAction::KeyUp
            })
            .await
            .is_err()
        );
        assert_eq!(board.keys.load(Ordering::SeqCst), 0);
    }
}
