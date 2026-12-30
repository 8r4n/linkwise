//! Classify a stream of receiver-checked Julian frame records. See rust/docs/chat.md.
//! No decoding of session traffic, authentication, geocoding or delivery inference.

use std::{
    collections::{BTreeMap, BTreeSet, VecDeque},
    io::{self, BufRead, Read, Write},
    ops::Range,
    process::ExitCode,
};

use linkwise::modem::{
    bw500::Frame,
    receiver::{ReceivedFrame, VaracObservation},
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

const LINE_LIMIT: usize = 8192;
const HISTORY: usize = 4096;

// Other recorder metadata, including any supplied varac object, is untrusted.
#[derive(Deserialize)]
struct Record {
    dial_hz: u64,
    bw: u16,
    mode: Option<String>,
    samples: Range<u64>,
    level: u8,
    control: u8,
    payload_hex: String,
}

#[derive(Default, Serialize)]
struct Counts {
    rows: u64,
    beacons: u64,
    notices: u64,
    unknown: u64,
    malformed: u64,
    oversized: u64,
    wrong_bandwidth: u64,
    unsupported: u64,
    duplicates: u64,
    conflicting_starts: u64,
    beacon_senders: usize,
    notice_pairs: usize,
    identity_limit_reached: bool,
    history_evictions: u64,
    dial_changes: u64,
    overlaps_or_rewinds: u64,
}

#[derive(Default)]
struct Stream {
    counts: Counts,
    // The first frame at each (dial, start) wins, within the bounded FIFO.
    starts: BTreeMap<(u64, u64), (u64, u8, [u8; 22])>,
    order: VecDeque<(u64, u64)>,
    previous: Option<(u64, u64)>,
    senders: BTreeSet<String>,
    pairs: BTreeSet<(String, String)>,
}

fn remember<T: Ord>(seen: &mut BTreeSet<T>, key: T, limited: &mut bool) -> usize {
    if seen.len() < HISTORY {
        seen.insert(key);
    } else if !seen.contains(&key) {
        *limited = true;
    }
    seen.len()
}

fn payload(hex: &str) -> Option<[u8; 22]> {
    if hex.len() != 44 || !hex.as_bytes().iter().all(u8::is_ascii_hexdigit) {
        return None;
    }
    let mut bytes = [0; 22];
    for (index, byte) in bytes.iter_mut().enumerate() {
        *byte = u8::from_str_radix(&hex[2 * index..2 * index + 2], 16).ok()?;
    }
    Some(bytes)
}

impl Stream {
    fn observe(&mut self, line: &[u8]) -> Option<VaracObservation> {
        let counts = &mut self.counts;
        let Ok(row) = serde_json::from_slice::<Record>(line) else {
            counts.malformed += 1;
            return None;
        };
        if row.dial_hz == 0 || row.samples.is_empty() {
            counts.malformed += 1;
            return None;
        }
        if row.bw != 500 {
            counts.wrong_bandwidth += 1;
            return None;
        }
        if row.level != 2 || row.mode.as_ref().is_some_and(|mode| mode != "USB") {
            counts.unsupported += 1;
            return None;
        }
        let Some(bytes) = payload(&row.payload_hex) else {
            counts.malformed += 1;
            return None;
        };
        let key = (row.dial_hz, row.samples.start);
        let frame = (row.samples.end, row.control, bytes);
        if let Some(first) = self.starts.get(&key) {
            if *first == frame {
                counts.duplicates += 1;
            } else {
                counts.conflicting_starts += 1;
            }
            return None;
        }
        if self.order.len() == HISTORY {
            self.starts.remove(&self.order.pop_front().unwrap());
            counts.history_evictions += 1;
        }
        self.starts.insert(key, frame);
        self.order.push_back(key);
        if let Some((dial, end)) = self.previous {
            if dial != row.dial_hz {
                counts.dial_changes += 1;
            } else if row.samples.start < end {
                counts.overlaps_or_rewinds += 1;
            }
        }
        self.previous = Some((row.dial_hz, row.samples.end));
        let observation = ReceivedFrame {
            samples: row.samples,
            level: row.level,
            frame: Frame {
                control: row.control,
                payload: bytes.to_vec(),
            },
        }
        .varac_observation();
        match &observation {
            Some(VaracObservation::Beacon { sender, .. }) => {
                counts.beacons += 1;
                counts.beacon_senders = remember(
                    &mut self.senders,
                    sender.clone(),
                    &mut counts.identity_limit_reached,
                );
            }
            Some(VaracObservation::VmailWaiting { sender, recipient }) => {
                counts.notices += 1;
                counts.notice_pairs = remember(
                    &mut self.pairs,
                    (sender.clone(), recipient.clone()),
                    &mut counts.identity_limit_reached,
                );
            }
            None => counts.unknown += 1,
        }
        observation
    }
}

fn private_detail(observation: VaracObservation) -> Value {
    let mut result = json!(observation);
    if let VaracObservation::Beacon { locator, .. } = observation {
        // Only the typed parser's six-character locator reaches this point.
        // A cell is 1/12 degree east-west and 1/24 degree north-south.
        let g = locator.as_bytes();
        let longitude = -180.0
            + 20.0 * f64::from(g[0] - b'A')
            + 2.0 * f64::from(g[2] - b'0')
            + (f64::from(g[4] - b'A') + 0.5) / 12.0;
        let latitude = -90.0
            + 10.0 * f64::from(g[1] - b'A')
            + f64::from(g[3] - b'0')
            + (f64::from(g[5] - b'A') + 0.5) / 24.0;
        result["cell_center_degrees"] = json!({"latitude":latitude,"longitude":longitude});
        result["cell_size_arc_minutes"] = json!({"latitude":2.5,"longitude":5.0});
    }
    result
}

#[derive(Clone, Copy, PartialEq)]
enum Output {
    Counts,
    Summary,
    Private,
}

fn emit(out: &mut impl Write, counts: &Counts, detail: Option<VaracObservation>) -> io::Result<()> {
    let mut update = json!(counts);
    if let Some(event) = detail {
        update["observation"] = private_detail(event);
    }
    writeln!(out, "{update}")?;
    out.flush()
}

fn run(mut input: impl BufRead, mut out: impl Write, output: Output) -> io::Result<()> {
    let mut stream = Stream::default();
    let mut line = Vec::new();
    loop {
        line.clear();
        let n = input
            .by_ref()
            .take(LINE_LIMIT as u64 + 1)
            .read_until(b'\n', &mut line)?;
        if n == 0 {
            break;
        }
        stream.counts.rows += 1;
        let observation = if n > LINE_LIMIT && line.last() != Some(&b'\n') {
            input.skip_until(b'\n')?;
            stream.counts.oversized += 1;
            None
        } else {
            stream.observe(&line)
        };
        match output {
            Output::Private => emit(&mut out, &stream.counts, observation)?,
            Output::Counts => emit(&mut out, &stream.counts, None)?,
            Output::Summary => {}
        }
    }
    if output == Output::Summary {
        emit(&mut out, &stream.counts, None)?;
    }
    Ok(())
}

fn main() -> ExitCode {
    let mut args = std::env::args_os().skip(1);
    let output = match (args.next(), args.next()) {
        (None, None) => Output::Counts,
        (Some(flag), None) if flag == "--summary" => Output::Summary,
        (Some(flag), None) if flag == "--private" => Output::Private,
        _ => {
            eprintln!("usage: varac_stream [--summary | --private] < frames.jsonl");
            return ExitCode::from(2);
        }
    };
    if run(io::stdin().lock(), io::stdout().lock(), output).is_err() {
        eprintln!("VarAC stream input or output failed");
        return ExitCode::FAILURE;
    }
    ExitCode::SUCCESS
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::BufReader;

    // Synthetic frames from modem::receiver::varac, no station captures.
    const BEACON: &str = "2164c27c49cc184183398548b4ea204081020f140000";
    const NOTICE: &str = "5039b5054d4000b701083000f29cda0fbf1400000000";
    const REVERSE: &str = "502dc0420c0039b5054d4000f29cda0fbf1400000000";

    fn row(hex: &str, start: u64) -> Value {
        json!({
            "level":2, "control":0, "samples":{"start":start, "end":start+10},
            "payload_hex":hex, "bw":500, "dial_hz":7_105_000,
            "varac":{"kind":"beacon", "sender":"SPOOF", "locator":"AA00AA"}
        })
    }

    fn output(input: &[u8], mode: Output) -> Vec<Value> {
        let mut bytes = Vec::new();
        run(BufReader::with_capacity(5, input), &mut bytes, mode).unwrap();
        let text = String::from_utf8(bytes).unwrap();
        for secret in [
            BEACON, NOTICE, REVERSE, "SPOOF", "AA00AA", "payload", "exchange", "delivery",
        ] {
            assert!(!text.contains(secret));
        }
        if mode != Output::Private {
            for secret in [
                "N0TEST",
                "K1ABC",
                "DN00AA",
                "locator",
                "latitude",
                "recipient",
                "observation",
            ] {
                assert!(!text.contains(secret));
            }
        }
        text.lines()
            .map(|line| serde_json::from_str(line).unwrap())
            .collect()
    }

    fn records(rows: &[Value]) -> Vec<u8> {
        rows.iter()
            .map(Value::to_string)
            .collect::<Vec<_>>()
            .join("\n")
            .into_bytes()
    }

    #[test]
    fn public_counts_distinguish_retranscriptions_repetitions_and_reciprocal_notices() {
        let input = records(&[
            row(BEACON, 0),
            row(BEACON, 0),
            row(NOTICE, 0),
            row(BEACON, 10),
            row(NOTICE, 20),
            row(&NOTICE.to_uppercase(), 30),
            row(REVERSE, 40),
        ]);
        let updates = output(&input, Output::Counts);
        assert_eq!(updates.len(), 7);
        assert_eq!(updates[0]["beacons"], 1);
        let total = &updates[6];
        assert_eq!(total["rows"], 7);
        assert_eq!(total["beacons"], 2);
        assert_eq!(total["beacon_senders"], 1);
        assert_eq!(total["notices"], 3);
        assert_eq!(total["notice_pairs"], 2);
        assert_eq!(total["duplicates"], 1);
        assert_eq!(total["conflicting_starts"], 1);
        assert_eq!(output(&input, Output::Summary), std::slice::from_ref(total));
    }

    #[test]
    fn k_beacons_use_the_same_envelope_and_privacy_rules() {
        // Synthetic KISS broadcasts with DN00AA and N0TEST.
        let k0 = "2164c25c49cc184183398548b4ea204081020f140000";
        let k1 = "2164c65c49cc184183398548b4ea204081020f140000";
        let kb = "21650a5c49cc184183398548b4ea204081020f140000";
        let mut bad_control = row(k0, 40);
        bad_control["control"] = json!(1);
        let input = records(&[
            row(k0, 0),
            row(k0, 0),
            row(k1, 10),
            row(kb, 20),
            row(&k1.replace("0f14", "0e14"), 30),
            bad_control,
        ]);
        let summary = output(&input, Output::Summary);
        let counts = &summary[0];
        assert_eq!(counts["rows"], 6);
        assert_eq!(counts["beacons"], 2);
        assert_eq!(counts["beacon_senders"], 1);
        assert_eq!(counts["notices"], 0);
        assert_eq!(counts["unknown"], 3);
        assert_eq!(counts["duplicates"], 1);
        let private = output(&input, Output::Private);
        for (index, update) in private.iter().enumerate() {
            if matches!(index, 0 | 2) {
                assert_eq!(update["observation"]["kind"], "beacon");
                assert_eq!(update["observation"]["locator"], "DN00AA");
                assert_eq!(update["observation"]["sender"], "N0TEST");
            } else {
                assert!(update.get("observation").is_none());
            }
        }
    }

    #[test]
    fn only_a_parsed_beacon_carries_its_own_grid_and_cell_dimensions() {
        let input = records(&[
            row(BEACON, 1),
            row(NOTICE, 11),
            row(NOTICE, 11),
            row(&"0".repeat(44), 21),
        ]);
        let updates = output(&input, Output::Private);
        let beacon = &updates[0]["observation"];
        assert_eq!(beacon["sender"], "N0TEST");
        assert_eq!(beacon["locator"], "DN00AA");
        let center = &beacon["cell_center_degrees"];
        assert!((center["latitude"].as_f64().unwrap() - 40.020833333).abs() < 1e-8);
        assert!((center["longitude"].as_f64().unwrap() + 119.958333333).abs() < 1e-8);
        assert_eq!(
            beacon["cell_size_arc_minutes"],
            json!({"latitude":2.5,"longitude":5.0})
        );
        assert_eq!(
            updates[1]["observation"],
            json!({
                "kind":"vmail_waiting","sender":"K1ABC","recipient":"N0TEST"
            })
        );
        assert!(updates[2].get("observation").is_none());
        assert!(updates[3].get("observation").is_none());
        assert_eq!(updates[3]["unknown"], 1);
    }

    #[test]
    fn oversized_and_malformed_lines_are_consumed_once_then_recover() {
        let mut input = vec![b'x'; 3 * LINE_LIMIT];
        input.extend_from_slice(b"\n\xff\n{\n\n");
        let short = row(&BEACON[..42], 0);
        let bad_sign = row(&format!("+0{}", &BEACON[2..]), 10);
        let mut bad_range = row(NOTICE, 20);
        bad_range["samples"]["end"] = json!(20);
        input.extend(records(&[short, bad_sign, bad_range, row(BEACON, 30)]));
        let updates = output(&input, Output::Private);
        assert_eq!(updates.len(), 8);
        assert_eq!(updates[7]["oversized"], 1);
        assert_eq!(updates[7]["malformed"], 6);
        assert_eq!(updates[7]["beacons"], 1);
        assert!(
            updates[..7]
                .iter()
                .all(|row| row.get("observation").is_none())
        );
    }

    #[test]
    fn invalid_bandwidth_level_mode_or_envelope_never_uses_supplied_annotation() {
        let mut rows: Vec<_> = (0..4).map(|i| row(NOTICE, i * 10)).collect();
        rows[0]["bw"] = json!(2300);
        rows[1]["level"] = json!(4);
        rows[2]["mode"] = json!("LSB");
        rows[3]["control"] = json!(128);
        let updates = output(&records(&rows), Output::Private);
        assert!(updates.iter().all(|r| r.get("observation").is_none()));
        assert_eq!(updates[3]["wrong_bandwidth"], 1);
        assert_eq!(updates[3]["unsupported"], 2);
        assert_eq!(updates[3]["unknown"], 1);
    }

    #[test]
    fn line_boundary_empty_summary_and_channel_discontinuities_are_explicit() {
        assert_eq!(output(b"", Output::Summary)[0]["rows"], 0);
        let mut input = row(BEACON, 50).to_string().into_bytes();
        input.resize(LINE_LIMIT, b' ');
        input.push(b'\n');
        let mut retuned = row(BEACON, 50);
        retuned["dial_hz"] = json!(14_105_000);
        input.extend(records(&[row(NOTICE, 45), retuned]));
        let result = output(&input, Output::Summary);
        assert_eq!(result[0]["beacons"], 2);
        assert_eq!(result[0]["overlaps_or_rewinds"], 1);
        assert_eq!(result[0]["dial_changes"], 1);
        assert_eq!(result[0]["duplicates"], 0);
    }

    #[test]
    fn long_streams_bound_both_frame_and_identity_history() {
        let mut stream = Stream::default();
        let mut identities = BTreeSet::new();
        let mut limited = false;
        for n in 0..=HISTORY {
            stream.observe(row(NOTICE, n as u64 * 10).to_string().as_bytes());
            remember(&mut identities, n, &mut limited);
        }
        assert_eq!(stream.starts.len(), HISTORY);
        assert_eq!(stream.order.len(), HISTORY);
        assert_eq!(stream.counts.history_evictions, 1);
        assert_eq!(identities.len(), HISTORY);
        assert!(limited);
    }
}
