//! Private frame-log replay. No identifiers or payloads in output.
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::File,
    io::{BufRead, BufReader},
    ops::Range,
    path::Path,
};

use linkwise::modem::{
    bw500::Frame,
    receiver::{ReceivedFrame, VaracObservation},
};
use serde::Deserialize;

#[derive(Deserialize)]
struct Record {
    level: u8,
    samples: Range<u64>,
    control: u8,
    payload_hex: String,
    dial_hz: u64,
    bw: u16,
}

#[test]
#[ignore = "requires the private 94-record Julian frame log, see rust/docs/chat.md"]
fn reconcile_julian_notices_and_beacons() {
    let path = std::env::var_os("LINKWISE_JULIAN_FRAMES").expect("set LINKWISE_JULIAN_FRAMES");
    let mut beacons = BTreeMap::new();
    let mut notices = BTreeMap::new();
    let mut payloads = BTreeSet::new();
    let log = std::fs::read_to_string(
        Path::new(env!("CARGO_MANIFEST_DIR")).join("../lab-notes/evidence/2026-12-14-vara-40m.csv"),
    )
    .unwrap();
    // The public 91-row sample assigns anonymous IDs in order of first
    // appearance, including addressees. Only compare those IDs and grid prefixes.
    let records: Vec<_> = log
        .lines()
        .skip(1)
        .map(|r| r.split(',').collect::<Vec<_>>())
        .collect();
    assert_eq!(records.len(), 91);
    let mut ids = BTreeMap::new();
    let mut alias = |call: &str| {
        let next = ids.len() + 1;
        format!("S{:02}", ids.entry(call.to_owned()).or_insert(next))
    };
    let mut end = 0;
    let mut count = 0;
    for (i, line) in BufReader::new(File::open(path).unwrap())
        .lines()
        .enumerate()
    {
        let row: Record = serde_json::from_str(&line.unwrap()).unwrap();
        assert_eq!((row.bw, row.dial_hz), (500, 7_105_000));
        assert!(row.samples.start >= end && row.samples.end > row.samples.start);
        end = row.samples.end;
        count += 1;
        assert!(row.payload_hex.is_ascii() && row.payload_hex.len() == 44);
        let payload = (0..44)
            .step_by(2)
            .map(|i| u8::from_str_radix(&row.payload_hex[i..i + 2], 16).unwrap())
            .collect();
        let frame = ReceivedFrame {
            level: row.level,
            samples: row.samples,
            frame: Frame {
                control: row.control,
                payload,
            },
        };
        match frame.varac_observation().expect("unclassified frame") {
            VaracObservation::Beacon { sender, locator } => {
                let id = alias(&sender);
                if let Some(record) = records.get(i) {
                    assert_eq!(record[5], "beacon");
                    assert_eq!(record[6], id);
                    assert!(locator.starts_with(record[8]));
                } else {
                    assert_eq!(["S04", "S12", "S08"][i - 91], id);
                }
                assert!(beacons.entry(sender).or_insert(locator.clone()) == &locator);
            }
            VaracObservation::VmailWaiting { sender, recipient } => {
                assert_eq!(records[i][5], "notice");
                assert_eq!(records[i][6], alias(&sender));
                assert_eq!(records[i][7], alias(&recipient));
                notices
                    .entry((sender, recipient))
                    .or_insert_with(Vec::new)
                    .push(i + 1);
                payloads.insert(frame.frame.payload);
            }
        }
        if i == 90 {
            assert_eq!(notices.values().map(Vec::len).sum::<usize>(), 8);
            assert_eq!(beacons.len(), 17);
        }
    }
    assert_eq!(count, 94);
    assert_eq!(beacons.len(), 17);
    assert_eq!(payloads.len(), 2);
    let mut groups = notices.into_values().collect::<Vec<_>>();
    groups.sort();
    assert_eq!(groups, [vec![5, 13, 26, 36, 45, 69], vec![18, 80]]);
}
