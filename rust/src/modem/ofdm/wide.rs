//! Kestrel's measured wide differential OFDM records, indexed by host speed level.
use super::Profile;

pub(super) fn profile(bandwidth_hz: u16, level: u8) -> Option<Profile> {
    let (first_bin, carriers) = match bandwidth_hz {
        2300 => (8, 49),
        2750 => (3, 59),
        _ => return None,
    };
    let (seed, coded, info, bpc) = match (bandwidth_hz, level) {
        (2300, 10) => (15_908_083, 14_406, 7_197, 2),
        (2300, 11) => (8_142_078, 14_406, 9_596, 2),
        (2300, 12) => (3_308_162, 14_406, 11_512, 2),
        (2300, 13) => (5_060_790, 21_609, 14_398, 3),
        (2300, 14) => (4_014_496, 21_609, 17_276, 3),
        (2750, 11) => (11_548_315, 17_346, 8_667, 2),
        (2750, 12) => (12_091_152, 17_346, 11_556, 2),
        (2750, 13) => (8_109_825, 17_346, 13_864, 2),
        (2750, 14) => (15_712_339, 26_019, 17_338, 3),
        _ => return None,
    };
    Some(Profile {
        seed,
        coded,
        info,
        bpc,
        first_bin,
        carriers,
        gaps: 1,
    })
}
