# Attended IC-7200 controls from a phone

The phone can approve **one bench attempt or unscored antenna check** and request a stop. The
operator stays at the physical power switch. Only the installed MCP client
requests PTT. The panel has no frequency, power, raw CAT, antenna, UPS,
or qualified field control. There is no automatic restart or next burst.
The phone and the Jetson share failure modes. If RF or PTT persists or
release is uncertain, remove radio power locally.

## Choose a phone action

Run `practice` first to test the browser without keying. Pairing alone
does not arm the radio. For a live check the operator verifies the
displayed profile and holds the button continuously. The station
starts the MCP client. Keep the phone visible through the release
prompt. Releasing early requests a stop.

| Task | Launch action | Recover an interrupted review |
| --- | --- | --- |
| [Bench commissioning](#one-physical-attempt) | `dummy-silent`, then `dummy-frame` | `review` |
| [Gain sweep](#dummy-load-audio-sweep) | `dummy-sweep` | `sweep-review` |
| [Matched playback comparison](#matched-playback-comparison) | `dummy-pair-zero`, then `dummy-pair-five` | `sweep-review` |
| [Single-count ALC check](#single-count-alc-check) | `dummy-alc-one` | `sweep-review` |
| [Silent ALC comparison](#silent-dummy-load-alc-diagnostic) | `dummy-alc`, then `dummy-alc-muted` | `sweep-review` |
| [Unscored antenna check](#separate-unscored-antenna-check) | `reception-check` or `operator-start` | `check-review` |

Each live action needs its own authorization and hold. If the review
is lost, use the corresponding recovery action with fresh pairing.
Recovery requests receive and reviews the existing incident. It cannot
start a new burst. Keep the lockout if release is uncertain. See
[PTT and recovery](../../rust/docs/mcp-usage.md#ptt-and-recovery) for
the distinction between a receive reply and observed RF release.

## Requirements

- Follow the [station installation and commissioning procedure](README.md).
  For all bench work keep the antenna disconnected, amplifier bypassed
  and rated dummy load selected. Check the active VFO, split, RIT,
  dial, source, audio mixer and duty cycle. For commissioning use an
  independent wattmeter and safely coupled analyzer. Record the quiet
  reading, units, instrument settings and approved limits. Unscored
  diagnostics report raw codes and cannot supply these measurements.
- Use a trusted private IPv4 LAN with the phone and Jetson on the same /24.
  Only expose the chosen TCP port to the intended local network. Avoid
  port forwarding, captive portals and public Wi-Fi. The Jetson needs an
  accurate clock. The phone needs HTTPS, same-origin POST, JavaScript
  and Pointer Events. Keep the page visible and the screen awake.
- Linux, Python 3.8 or later and the original dependencies are required.
  The tested package was the pure Python wheel for h11 0.16.0.
  Verify its hash against the [published wheel](https://pypi.org/project/h11/0.16.0/#files).
  Use an administrator-managed, read-only installation with Python
  user packages disabled. Do not load modules from writable directories.
  The test suite also needs this dependency.
- Keep the server certificate and private key outside the repository.
  The certificate must match the chosen IP address. Use a certificate
  the operator can authenticate. For a temporary station certificate,
  verify its full SHA-256 fingerprint out of band on the phone before
  entering a pairing code. If the browser cannot verify it, stop.
  Do not install a general-purpose root certificate or disable TLS checks.

A station maintainer can prepare the Python dependency without running pip.
From a directory containing the verified wheel, with administrator access,
run the following in a new destination. Set T to the installed directory.

```sh
T=/usr/local/libexec/linkwise-attended
wheel=h11-0.16.0-py3-none-any.whl
echo "63cf8bbe7522de3bf65932fda1d9c2772064ffb3dae62d55932da54b31cb6c86  $wheel" | sha256sum -c -
python3 -m zipfile -e "$wheel" package
sudo cp -r package/h11 "$T/"
sudo cp package/h11-0.16.0.dist-info/licenses/LICENSE.txt "$T/h11/"
sudo chown -R root:agent "$T/h11"
sudo chmod -R u=rwX,g=rX,o= "$T/h11"
```

Install phone.py, phone.html, phone_http.py, phone_run.py, supervisor.py, station.py,
fragments.py, telemetry.py, client.py and ic7200.py together in T under root ownership and mode 0640
with a station-readable group. Install the binaries as described in
the main procedure. Preserve the persistent journal.

## Practice before live use

The launcher can run without a local terminal. Use the local IP of the
station interface in BIND. Supply a PEM certificate and private key
with mode 0600. One instance serves one pairing, then exits. The
pairing code and fingerprint are printed privately to the launcher.
Do not put the pairing code in a URL, issue, or shared log.

```sh
python3 -B -E -s "$T/phone.py" practice --bind "$BIND" --cert "$CERT" --key "$KEY"
```

Open the displayed HTTPS address on the intended phone, verify its
identity, and type the one-time code. In **NO RF** mode, check the
boxes, press continuously until prompted to let go and close the review.
Match the receipt on the phone to the private launcher log. Practice exercises no station hardware. A second practice launch can
test early release and STOP. A failure closes the attempt. Practice
expires after eight minutes. Four wrong codes close the listener.

## One physical attempt

This section covers `dummy-silent` and `dummy-frame` commissioning.
Use a fresh, reviewed root-owned profile and matching WAV for each stage.
The existing authorization interval is 10 to 60 seconds. Allow time for
pairing, scaled decode, radio checks and the burst within that interval.
The supervisor rechecks time before arming, after journal writes and
immediately before keying. A missed window requires a new authorization.

The bench interface accepts only minimum radio power code 0, a release limit at
most 500 ms, audio multiplier at most 100/1000, and meter trip codes at
most 83 forward and 80 SWR. These are conservative commissioning bounds
on top of the existing limits. The nominal Hamlib table gives 20 W and
2:1 at those two meter codes. **Never use a model table as proof of
power.** A setting of zero selects minimum output. It does not inhibit
transmission. Use the independent instruments. The silent trial trips on
any nonzero forward code. The minimum-code bench record cannot satisfy a
field profile. Further measured calibration and separate approval are
necessary before the qualified field stage.

The following station-side launch can lead to RF. Select only the
authorized stage. The first bench stage is dummy-silent. Only a completed and
accepted silent review with matching settings enables dummy-frame.

```sh
python3 -B -E -s "$T/phone.py" "$STAGE" --bind "$BIND" --cert "$CERT" --key "$KEY"
```

Verify the stage, frame ID, limits and expiry on the paired screen.
Check both boxes and hold the button continuously. After 1.5 seconds
the worker may start the one-shot MCP client. Keep holding through RX
verification. Lift the finger, move it off the control, or use STOP
to abort. Browser focus loss or disconnect also requests cancellation.
The browser answers fresh challenges. A gap of 350 ms ends an active
hold. The separate worker checks monotonic freshness even if the web
server stalls. Detection and release can take additional time due to
scheduling, CAT traffic and device failures. The independent manual stop
remains essential.

For the bench, review panel RX, audio closure, analyzer return below the agreed
threshold, peak forward and reflected watts and SWR. Enter zeros only
for observed silence. If in doubt, decline qualification. Recovery
requests RX again and requires three independent queries plus a final
check. An interrupted attempt keeps the lockout. To review an existing
bench lockout without arming, launch with STAGE set to review and a
fresh pairing code. A fault cannot become a pass through review.
The machine verdict for independent RF release remains unverified.
Scheduled listeners expire after four minutes including review. No daemon
starts at boot. Keep profiles, traces, TLS keys and reviews private.

## Separate unscored antenna check

Use this mode only to answer whether the receiver decodes a fresh ID.
The operator must explicitly authorize an attended antenna transmission.
This mode does not require a prior bench pass or external measurements.
It cannot certify a transmitter, qualify another stage or supply a timed
path result. A failed bench record stays failed.

Use the [profile schema](README.md#profile-and-acceptance) with purpose
`reception-check` and rehearsal `none`. Include `dial_hz` as an integer.
On 40 m use 7096500 or 7098500. The 20 m comparison uses 14105000 or 14113500
with nominal 40% RF and 80% audio. The
60% option allows nominal 25% RF on [40 m](#reduced-drive-at-7098000-mhz)
or nominal 25% or 40% RF on [20 m](#reduced-drive-at-14115000-mhz).
The phone displays the selected
dial and center. The MCP client compares the dial from the approved
profile with the reported station state before requesting a permit.
No dial changes are issued by this mode. Omit `calibration`,
`power_calibration`, `analyzer_floor`, `load_watts` and `meter_watts`.
Use the minimum setting unless the operator explicitly approves one of
the two nominal RF settings below. Keep the meter and timing limits,
a fresh approval and a verified waveform. Where specified, watt and SWR
limits are operator ceilings. Raw trips are additional guards and cannot
establish actual watts or ratio.
The radio must report RX, zero idle forward, SWR and ALC codes and the
tuner engaged. No tune is attempted. Keep all other station checks in force.

Select the ALC meter and watch the [marked zone on the IC-7200](https://icomuk.co.uk/files/icom/PDF/productManual/IC-7200%20instruction%20manual.pdf#page=48).
Release the hold at the top of the zone or if you lose sight of it.
Use the manual stop if release is uncertain. The supervisor also stops
this check on a raw ALC sample of 120 or higher. That backup threshold
comes from the [Hamlib IC-7200 normalization endpoint](https://github.com/Hamlib/Hamlib/blob/4.7.2/rigs/icom/ic7200.c#L65-L69).
Its correspondence to the panel mark is unverified. Polling can miss
brief peaks. Leave the approved drive fixed. The dummy-load modes
retain their own tighter limits.

Start the authorized receiver recording separately on the matching USB dial.
The 7.096500 MHz dial places the 1500 Hz audio center at 7.098000 MHz.
The 7.098500 MHz dial puts it at 7.100000 MHz.
On 20 m the 14.105000 and 14.113500 MHz dials put it at 14.106500
and 14.115000 MHz respectively. Each change of channel requires separate
clearance. There is no automatic fallback.
Confirm live audio, clear channel across the 500 Hz signal at the selected
center, data privileges, safe antenna area, matched antenna through
the tuner, amplifier bypassed, analyzer detached, station ID plan and
local power stop. The phone asks the operator to verify these conditions.
It has no telemetry from the remote receiver. The default payload is a random
ID. The operator handles identification separately even when sending text.

If the operator needs time to copy the code, generate it privately up to
three minutes before the reception panel starts. In a private directory
create a fresh file once and share its contents directly with the operator.

```sh
umask 077
python3 -c 'import secrets; open("pair-once","x").write(secrets.token_hex(8))'
```

For this option only, append `--pairing-file "$PWD/pair-once"` to the launch.
The launcher consumes a private, regular, single-link file owned by the
station account. It removes the file before serving, without printing the
code again. Discard any unused file. An advance code grants no additional
time to arm and does not start a listener. Open the page only after the
station confirms it is listening.

Set STAGE to `reception-check` in the launch above. Pair with a fresh
page showing **ON AIR · UNSCORED**. The same continuous hold, one-use
permit, independent software heartbeat, meter polling and 6.2 second
deadline apply. Stop if the channel or recording changes. Verify panel RX
and stopped audio before closing the unscored review. The supervisor
checks three RX replies within the selected limit and queries RX again
during review. In case of uncertainty use the manual power stop. Use
`check-review` for release-only recovery with a fresh pairing. No review
can set acceptance or independent RF verification for this mode.

Search the private recording for the exact control, level and payload.
Log capture continuity, any faults and the release result separately.
A missing decode cannot distinguish propagation, interference, receiver
failure or absent RF. Even successful reception cannot establish NVIS
as the propagation mechanism.

### Let the operator choose the start

For the single unscored check only, replace both scheduling fields
`from_s` and `until_s` with `"start": "operator-start"` in the approved
reception profile. Use `operator-start` as the launch action with the
same private TLS settings. This option prints its own fresh code.
It waits for a single authenticated handset. Pairing and tapping
**Prepare receiver** have no wall-clock deadline. In standby no radio device opens at pairing. STOP or shutting down the listener cancels the session.
Close the listener and retire the profile when attendance ends.

The operator must stay at the station and keep the page in the foreground.
Preparation starts the separate receiver workflow described below.
Alternatively the local operator may have the recorder running before
pairing. With a fresh matching live record, the panel skips standby.
The first hold challenge starts only after the on-screen press. No
challenge is queued while the operator reads the ready page.
On the hold page check live recording, channel clearance and all listed
station conditions. The hold page has no scheduled expiry. It requires
continuous receiver and phone connectivity. A qualifying hold opens
a single internal 30-second authorization for the local MCP exchange.
The five-second permit and 6.2-second maximum key interval still apply.
A new frame or a later attempt requires a fresh profile and new pairing.

#### Higher audio drive at minimum RF power

For an explicitly authorized comparison, use `operator-start` with
`purpose` set to `reception-check`, `dial_hz` 7096500, `power_code` 0,
`usb_gain` 239 and `gain_permille` 200, 400 or 800 for 20%, 40% or 80% digital
drive respectively. Use a fresh reference, ID and phone hold for
each individually authorized attempt.
The phone displays the digital audio percentage and radio USB level.
Check those values before holding. The software accepts these three
steps in addition to the existing range through 10%. All three require
a phone hold and the baseline mixer lock. The separate 40% RF profile
below also permits the 80% step.

Before this check, verify both PCM playback channels are unmuted at
−20 dB. The supervisor locks the switch and volume controls without
writing them. It checks the mixer before keying and again at each
PTT poll. A mismatch blocks keying or stops the active session.
Review the journal's `mixer` readings alongside the meter codes and
release timing. A doubled digital amplitude does not establish a
change in RF watts. Verify the mixer again after review.

#### Nominal quarter-power option

For the original 5% audio check at 7.096500 MHz USB, use the
following quarter-scale configuration with explicit approval.
`nominal_percent` 25, `power_code` 63, `max_watts` 25 and `gain_permille` 50.
The code follows the integer conversion of 0.25 times 255 in Hamlib.
The station reads and verifies this setpoint. The phone displays
**Nominal 25% · watts unverified**. This setting cannot establish 25 W.
The forward trip stays at or below 83 and the SWR trip at or below 80.
Hamlib's nominal meter table associates 83 with 20 W. A trip ends the
attempt. There is no automatic output adjustment or retry.

The station operator controls the USB playback mixer separately.
Record and verify both channels before the attempt and restore them
after release. The profile cannot detect a change to that mixer.
Never infer RF power from an audio setting. All other stages retain
their prior restrictions.

#### Reduced drive at 7.098000 MHz

For a 40 m comparison with the 25% RF and 60% audio run on 20 m,
use the 25% row below with `dial_hz` **7096500**. Verify the phone shows
**7.096500 MHz USB · 7.098000 MHz center**, **Nominal 25% RF · watts
unmeasured** and **Audio 60%**. A nominal 40% setting cannot be used
with 60% audio on this dial. Keep `power_basis` set to `setting-only`
and omit `max_watts`. The original 5% check has its own separate limits.

Match and clear the 40 m channel independently. Use a new approval and
reference, the same 1,500 Hz offset, locked mixer, receiver settings,
30 s margins and continuous hold described below. Confirm live recording
at 7.096500 MHz USB before holding. The comparison with ceilings 95 and
80 still stops on forward 96, SWR 81 or ALC 120. Verify three RX replies
within 500 ms and confirm panel RX and stopped audio. A trip ends the
attempt. Equal settings on two bands cannot establish equal radiated power.

#### Reduced drive at 14.115000 MHz

Use `purpose` set to `reception-check`, `start` set to `operator-start`,
`dial_hz` 14113500 and `gain_permille` **600**. Require a fresh reference,
approval, live recording and continuous phone hold for each attempt.
Choose one explicitly authorized RF setting. Omit `max_watts` and use
`power_basis` set to `setting-only` for either row.

| `nominal_percent` | `power_code` | Expected CI-V | Phone display with Audio 60% |
| --- | --- | --- | --- |
| 25 | 63 | `0063` | Nominal 25% RF · watts unmeasured |
| 40 | 102 | `0102` | Nominal 40% RF · watts unmeasured |

Check the panel and displayed setting before holding. The supervisor
verifies the selected control. It never changes the RF setting.
Use `lead_ms` 100, `release_ms` 500 and `usb_gain` 239.
Apply the same clearance, match, ALC watch and 30 s recording margins
as the 80% comparison below.
The 14.113500 MHz USB dial plus the 1,500 Hz offset puts
the frame at 14.115000 MHz. Leave the radio USB level at 239 and both
playback channels at −20 dB. With the comparison ceilings of 95 and 80,
the first observed forward code ≥96, SWR ≥81 or ALC ≥120 stops the run.
The 500 ms check still requires three RX replies. Never retry automatically.

The change reduces requested PCM amplitude by 2.50 dB relative to 80%.
It cannot predict RF watts. Score this operating point separately from
the 80% comparison. The only other reduced-drive dial is
[7.096500 MHz USB](#reduced-drive-at-7098000-mhz) with nominal 25% RF.

#### Nominal 40% RF with 80% audio

Use this setting only for a separately authorized, attended
`reception-check` with `start` set to `operator-start`. Confirm that
the installed equipment supports the digital duty cycle and that the
operator accepts unmeasured RF power. If a watt ceiling must be enforced,
this profile is unsuitable. It omits `max_watts` and requires the following
values in addition to the ordinary reception checks.

| Field | Required value |
| --- | --- |
| `power_basis`, `nominal_percent`, `power_code` | `setting-only`, 40, 102 |
| `dial_hz` | 7096500, 14105000 or 14113500 |
| `usb_gain`, `gain_permille` | 239, 800 |
| `lead_ms`, `release_ms` | 100, 500 |

For a 20 m comparison, check privileges, local clearance, antenna match
and equipment ratings on that band. A match on the previous band does
not establish a match on the new band. Set the receiver to the same USB
dial with its 300–2600 Hz passband and fixed gain. Bind readiness to the
new frame ID, approval and dial. Use the same frozen decoder, one fresh
identifier and 30 seconds of continuous background before and after.
A successful decode demonstrates reception on that visit. Differences
in antenna response, interference and time can affect the comparison.

Verify the USB dial, engaged tuner and nominal 40% RF on the panel
before holding. The supervisor checks CI-V readback `0102` and locks
both unmuted mixer channels at −20 dB. It does not set RF power.
The phone must display **Nominal 40% RF · watts unmeasured** and
**Audio 80%**. Watch the marked ALC zone throughout the hold. The raw
forward ceiling normally stays at or below 83. For the operator-approved
comparison only, explicitly set `max_forward_code` to 95. Confirm the
phone displays **Raw trips above 95 forward / 80 SWR** when using
the standard SWR ceiling. Values 84–94 are invalid as profile ceilings.
The supervisor releases on a forward sample of 96 or higher with this
option. Profiles set to 83 continue to trip at 84. SWR above its ceiling
(at most 80) or ALC at or above 120 also stops the attempt.

[Hamlib's nominal curve](https://github.com/Hamlib/Hamlib/blob/4.7.2/rigs/icom/ic7200.c#L70-L85)
maps 95 to 25 W. The sampled stop cannot enforce a physical watt
ceiling. Never use it to infer peak output between polls. Check three
RX replies within 500 ms of release and review the physical panel and
audio stop. A new attempt requires a new authorization and frame.
No calibration or qualification result follows from the control setting.

#### Optional text on the 40 m comparison

For the phone-held 7.096500 MHz USB comparison at nominal 40% RF and
80% audio, the private profile may include `"payload_text": "TEST42"`.
Use one to nine ASCII uppercase letters or digits. Omit the field for
the usual random ID payload. Keep the fresh `frame_id` and `approval`
even with text. The ID still binds the recorder, permit and spent journal
to this attempt. Only the local profile can select the text.

Render the Level 1 control 153 waveform from the text right-padded to
nine bytes with ASCII spaces. For example, the six characters above give
hex `544553543432202020`. Hash the source WAV as usual. The supervisor
decodes the scaled audio and checks all nine bytes before arming. Verify
both the displayed ID and payload before holding. Score the returned
bytes including padding, using only receiver audio as decoder input.
A repeated message lacks the freshness evidence of a random challenge.
Keep text, digests and recordings private. All trips, phone hold and
identification requirements still apply.

#### Interface to the supervised recorder

Run a trusted independent recorder as the station account. Use the
private station directory. Replace ID below with the approved frame ID.
The phone writes `listen-ID` exclusively after the Prepare action. It
contains the approval ID and USB dial in Hz. Verify both before accessing
the authorized receiver. Check the local channel and the receiver stream
before reporting readiness. On receiver failure publish `failed-ID`.
The preparation request fails after 100 seconds without a live receiver.

Atomically publish `live-ID` with the same JSON keys `approval` and
`dial_hz`, plus `stamp` from the same host's Python `time.monotonic()`.
Refresh only while actual audio blocks arrive and checks pass. Remove
the file on failure or disconnect. The supervisor requires a matching
stamp less than three seconds old during hold. It stops passing hold
heartbeats when readiness fails. Stale telemetry, a failed process and
a recording gap invalidate evidence. The recorder has no PTT command.
Limit retention to the authorized duration, for example with a rolling
buffer saved around `spent-ID`. That file records consumption of the
permit and cannot establish that RF was emitted. Verify the session log,
receiver audio and exact decode independently. The station account
remains a trust boundary.

## Tests

Run the main offline suite with ATTENDED_TEST_BINARY set. The phone
tests use an in-memory radio, temporary state and a virtual player.
They exercise cancellation, replay, stale holds, invalid settings,
pairing, client disconnect and the actual MCP protocol. They cannot
measure Wi-Fi stability, physical release, RF output or instrument accuracy.

## Dummy-load audio sweep

The [telemetry fields](../../rust/docs/mcp-usage.md#reading-radio-and-audio-snapshots)
are available in the private result journal even on an early meter trip.
Pairing starts an RX preflight. Waiting at the hold screen can make those
samples stale. The separate safety checks still run immediately before
the permit and key-up. Do not open a second serial client to refresh RX.

This unscored diagnostic has its own profile and review. It cannot qualify
a bench or field stage. Each launch permits one held attempt. No automatic
step, retry, station identification or antenna operation is provided.

Use the installation and LAN controls above. Install the matching MCP
binary, supervisor, telemetry module and ALSA player together. The mixer guard targets the station's
64-bit little-endian Linux sound control ABI and paired PCM2901. It uses
control IDs 3 and 4, a joined switch and two 1 dB playback controls with
0 dB at 128. Check these names and scales using `amixer -c CODEC contents`.
Stop other audio clients. Verify an unmuted −20 dB baseline on both
channels. A desktop audio service restart can change the actual mixer.
Follow the [PulseAudio isolation check](LOOPBACK.md#isolate-the-ic-7200-from-desktop-audio)
while idle, especially after changing USB ports. Finish that check
before launching the phone listener. Do not operate with a different
codec layout.

The operator must physically isolate the antenna and AA-600 and connect
a rated 50 W or larger dummy load directly. Bypass the amplifier and
tuner. Verify the VFO, split and RIT, power stop, rating and duty cycle.
The hardware control checks cannot identify the load. Use minimum power,
7.098500 MHz USB, filter 2, USB modulation code 239, tuner off and quiet
idle meters. Stay beside the independent power stop. Monitor panel TX/RX.

Prepare a private single-use profile and matching WAV as described in the
[installation instructions](README.md). Use these fields for this mode.

| Fields | Value or meaning |
| --- | --- |
| `purpose`, `start` | `dummy-sweep`, `operator-start`. Omit the timed window and dial override |
| `frame_id`, `sha256`, `device_sha256`, `approval` | Fresh ID and approval, exact source hash, paired station fingerprint |
| `power_code`, `usb_gain`, `load_watts` | 0, 239, actual load rating of at least 50 |
| `max_forward_code`, `max_swr_code` | At most 83 and 80. Existing hard trips still apply |
| `max_watts`, `swr_hundredths` | Operator ceilings at most 25 and 300. No watt calibration inferred |
| `release_ms`, `lead_ms` | At most 500 for three RX replies, 10–300 for the keyed lead-in |
| `gain_permille` | One of 50, 100, 200, 400, in increasing order |
| `rehearsal` | `none` for 50, then the immediately preceding reviewed sweep session ID |

```sh
python3 -B -E -s "$T/phone.py" dummy-sweep --bind "$BIND" --cert "$CERT" --key "$KEY"
```

Authenticate the certificate, pair, verify the displayed gain, check both
boxes and hold for that step. Release to abort. There is no countdown to
start. The hold opens a 30-second permit window and the 6.2 s hard PTT
deadline still applies. During the attempt the worker locks the playback
controls, sets −10 dB, checks before keying and with each PTT poll, then
restores −20 dB on exit. Confirm restoration independently after faults
or service changes. A process or host failure can prevent restoration.

The first raw ALC above zero or forward above 1 ends the sweep immediately.
The silent control reached 1. This is a conservative stopping rule, not a
calibration. An endpoint appears as a fault with the meter name, since
the frame was interrupted. A missing sample remains unknown. Verify RX
and stopped audio before closing review. For a lost review use the same
launch with `sweep-review` instead of `dummy-sweep` for release only.
Never advance after a trip, failure or ambiguous release. A later step
requires a clean, reviewed, fully played preceding frame with all three
meters, unchanged limits and a new authorization record. Keep raw journal
events private. Compare samples after the play event to the keyed lead-in.
A functional digital path and inactive ALC cannot alone prove RF output.

## Matched playback comparison

Both observations **key the radio**. Use the [dummy-load setup](#dummy-load-audio-sweep),
including direct rated load, isolated antenna and AA-600, bypassed amp
and tuner, operator at the manual power stop, LOW and USB 239.
Install matching supervisor, station, client and phone files. Keep
the radio in RX while preparing each new private profile.

Use the same equipment and limits for both holds. Set `start` to
`operator-start`, `lead_ms` to 120, `release_ms` to 500 and
`max_forward_code` to 1. Keep the idle mixer unmuted at −20 dB.
Both runs select −10 dB and use the same ALSA player and CI-V poll
order. Give each a fresh approval, frame ID and matching source hash.

| Hold | Purpose | Gain in thousandths | Source | Rehearsal |
| --- | --- | ---: | --- | --- |
| A | `dummy-pair-zero` | 0 | 258,048 zero mono samples, 48 kHz PCM16 WAV | `none` |
| B | `dummy-pair-five` | 50 | Full verified BW500 reference | Reviewed A session ID |

For A only, launch the zero control with the following command.

```sh
python3 -B -E -s "$T/phone.py" dummy-pair-zero --bind "$BIND" --cert "$CERT" --key "$KEY"
```

Verify the certificate, **DUMMY LOAD · MATCHED PAIR** and **A · keyed
digital silence**. Check both boxes. Hold continuously until the RX
prompt. Release to abort. Cut power locally if PTT persists. Confirm
panel RX and stopped audio before selecting **Close observation**.
Use `sweep-review` for interrupted review. Confirm −20 dB idle gain.

The supervisor permits one raw ALC 1 after it sees ALSA accept frames.
Earlier, larger or repeated positive ALC, forward above 1, an SWR trip,
lost hold or a fault stops the run. The observation ends on the first
supervisor tick at least 1 s after the TX reply. The 1.2 s software
limit from assertion reserves 100 ms for a pending transaction.
A normal end requires at least 36,000 observed accepted frames and two
polls per meter. The player is intentionally stopped before drain.
Expect `audio_complete` false for both runs, including a clean window.
Three RX confirmations must arrive within 500 ms of release request.

Only a completed, reviewed, unused A can support B. After loading the
separate B profile and reference, repeat the same checks and launch B.

```sh
python3 -B -E -s "$T/phone.py" dummy-pair-five --bind "$BIND" --cert "$CERT" --key "$KEY"
```

Verify **B · 5% audio** before the separate hold. Use the same release,
review and idle checks. Compare [saved meter polls](README.md#compare-saved-alc-and-forward-readings)
over the common interval. A missing tail is unknown. Neither result
qualifies RF output, authorizes a gain step or triggers another hold.

## Single-count ALC check

This separate unscored MCP diagnostic keys the radio and plays one 5%
frame. Follow the [dummy-load setup](#dummy-load-audio-sweep), including
the direct 50 W or larger load, isolated antenna and AA-600, operator
at the manual stop, tuner and amplifier bypassed, LOW and USB 239.
Use a new single-use 5% profile and matching reference. Set `purpose`
to `dummy-alc-one`, `start` to `operator-start`, `rehearsal` to `none`,
`gain_permille` to 50, `lead_ms` to 120 and `release_ms` to 500.

```sh
python3 -B -E -s "$T/phone.py" dummy-alc-one --bind "$BIND" --cert "$CERT" --key "$KEY"
```

Verify the certificate and **DUMMY LOAD · ONE COUNT** on the phone.
Check the setup and hold **Hold for 5% check** through the RX prompt.
Release to abort. Stop power locally if PTT persists. Verify panel RX
and stopped audio before **Close 5% check**. Use `sweep-review` for an
interrupted review. Confirm the idle mixer has returned to −20 dB.

The supervisor stops on any positive ALC until it observes ALSA accepting
frames. It then permits one raw `0001` and journals `alc_one_used` with
the accepted frame count. Any larger reading or another positive reply
stops the attempt, even after intervening zeros. A forward code above 1,
an SWR trip, loss of hold or a fault still requests release. The 6.2 s
PTT limit and three-reply RX check apply. These are software observations.
They cannot establish RF output, linearity or physical release timing.
Even a clean review with zero ALC cannot qualify the bench or advance
the gain sweep. The regular sweep still stops at the first positive ALC.

## Silent dummy-load ALC diagnostic

This separate unscored operation keys the transmitter. It requires
fresh authorization, a phone hold and the same direct dummy load,
bypassed amplifier and tuner, isolated antenna and AA-600, LOW power,
USB code 239, locked 7.098500 MHz USB filter 2, local stop and panel
checks as the sweep. Keep the manual stop within reach. The normal
sweep still stops on any nonzero ALC code.

Use only after a reviewed 5% sweep stopped on raw ALC 9 before the
playback request. The private operator-start profile has purpose
`dummy-alc`, a fresh approval and frame ID, and the preceding sweep
session ID in `rehearsal`. Copy its equipment, power, timing and SWR
limits. Set `gain_permille` to 0 and `max_forward_code` to 1.
Supply a new reference WAV with exactly 258,048 zero-valued mono PCM16
samples at 48 kHz and its matching SHA-256 digest. The supervisor
reserves the USB codec and applies the same temporary −10 dB mixer
setting. It never sends the playback command. The earlier lead delay
remains in the profile for setup comparison only.

Install the reviewed files together as above and launch one session.

```sh
python3 -B -E -s "$T/phone.py" dummy-alc --bind "$BIND" --cert "$CERT" --key "$KEY"
```

Verify the certificate and the **Silent ALC check** screen. Hold to
authorize once. Release to abort. The supervisor allows up to 300 ms
from the assertion request and reserves the last 100 ms for a pending
CI-V transaction. The poll order is PTT, ALC, forward, SWR, ALC.
ALC above 9, forward above 1, an SWR trip or any fault requests release.
Three RX replies must complete within 500 ms of the release request.
These software times do not guarantee physical RF timing.

Verify panel RX and stopped audio before selecting **Close silent check**.
Use the release-only `sweep-review` action after an interrupted review.
The check cannot qualify or advance a sweep. Use the [offline audit](README.md#compare-saved-alc-and-forward-readings)
to compare replies. A short series of polls cannot resolve changes
between samples or establish calibrated RF output.

### Matched control with the playback switch muted

Use `dummy-alc-muted` for one separately authorized comparison with
the completed unmuted check. Keep the direct dummy load and operator
safeguards above. The original check must have a closed phone review,
no playback, all three raw meters and verified unmuted mixer samples.
Use its reviewed session ID as `rehearsal`, retain the same zero WAV,
device, limits and settings, and provide a new frame ID and approval.
Install the updated supervisor, phone assets and client together.

```sh
python3 -B -E -s "$T/phone.py" dummy-alc-muted --bind "$BIND" --cert "$CERT" --key "$KEY"
```

Verify the title **Muted silent ALC check** before holding. The guard
locks the paired PCM2901 controls, opens with both channels at −20 dB
and playback enabled, then switches playback off before selecting
−10 dB. The joined hardware switch must read off before assertion
and during PTT polls. The silence requirement, 300 ms software limit,
meter stops and RX checks remain the same. The unscored review closes
the one attempt with **Close silent check**.

The guard restores −20 dB before checking RX and enabling the switch
again. If RX cannot be confirmed it leaves the switch muted. After an
interruption check the panel, independent power stop and actual controls
before any further work. Compare `mixer` events and the raw CI-V samples
in the private results. A mute readback verifies the configured switch
state. It cannot measure analog isolation or RF output.
