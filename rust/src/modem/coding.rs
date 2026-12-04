//! VARA HF DATA coding following [Saul St John's protocol measurements, §3](https://github.com/sstjohn/hfmodem/blob/f6b6cf4e07eac6f5d33b631b94b048847bac3658/docs/protocols/vara/03-coding.md).
//! See `rust/docs/modem.md` for fixture provenance.

pub(super) struct Random24(pub u32);

impl Random24 {
    pub(super) fn advance(&mut self) -> u32 {
        self.0 = self.0.wrapping_mul(0x43fd_43fd).wrapping_add(0xc3_9ec3) & 0xff_ffff;
        self.0
    }

    pub(super) fn draw(&mut self, size: usize) -> usize {
        // The wire generator rounds the product to single precision.
        (self.advance() as f32 * (1.0 / 16_777_216.0) * size as f32) as usize
    }

    pub(super) fn permutation(&mut self, size: usize) -> Vec<usize> {
        let mut result = Vec::with_capacity(size);
        let mut seen = vec![false; size];
        while result.len() < size {
            let value = self.draw(size);
            if !std::mem::replace(&mut seen[value], true) {
                result.push(value);
            }
        }
        result
    }
}

pub(super) fn encode_frame<const BYTES: usize, const CELLS: usize>(
    frame: &[u8; BYTES],
    channel: &[usize],
    turbo: &[usize],
) -> Option<[u8; CELLS]> {
    if channel.len() != CELLS {
        return None;
    }
    encode_wire(frame, channel, turbo)?.try_into().ok()
}

pub(super) fn encode_wire(frame: &[u8], channel: &[usize], turbo: &[usize]) -> Option<Vec<u8>> {
    if frame.len() < 2 || turbo.len() / 8 != frame.len() {
        return None;
    }
    let (body, checksum) = frame.split_at(frame.len() - 2);
    if crc(body).to_be_bytes() != checksum {
        return None;
    }
    let mut information: Vec<_> = frame
        .iter()
        .flat_map(|byte| (0..8).rev().map(move |shift| (byte >> shift) & 1))
        .collect();
    information.resize(turbo.len(), 0);
    whiten(&mut information);
    let coded = encode(&information, turbo, channel.len())?;
    Some(channel.iter().map(|&i| coded[i]).collect())
}

pub(super) fn decode_frame<const BYTES: usize, const CELLS: usize>(
    cells: &[f64; CELLS],
    channel: &[usize],
    turbo: &[usize],
) -> Option<[u8; BYTES]> {
    if turbo.len() / 8 != BYTES {
        return None;
    }
    decode_wire(cells, channel, turbo)?.try_into().ok()
}

pub(super) fn decode_wire(cells: &[f64], channel: &[usize], turbo: &[usize]) -> Option<Vec<u8>> {
    let bytes = turbo.len() / 8;
    if bytes < 2 || cells.len() != channel.len() {
        return None;
    }
    let mut coded = vec![0.0; cells.len()];
    for (position, &cell) in channel.iter().zip(cells) {
        coded[*position] = cell;
    }
    decode(&coded, turbo, |bits| {
        let mut information = bits.to_vec();
        whiten(&mut information);
        let mut frame = vec![0; bytes];
        for (byte, bits) in frame.iter_mut().zip(information.as_chunks::<8>().0) {
            *byte = bits.iter().fold(0, |value, bit| (value << 1) | bit);
        }
        let (body, checksum) = frame.split_at(bytes - 2);
        (crc(body).to_be_bytes() == checksum).then_some(frame)
    })
}

pub(super) fn crc(bytes: &[u8]) -> u16 {
    let mut register = 0xffff_u16;
    for &byte in bytes {
        register ^= u16::from(byte) << 8;
        for _ in 0..8 {
            let polynomial = if register & 0x8000 != 0 { 0x1021 } else { 0 };
            register = (register << 1) ^ polynomial;
        }
    }
    !register
}

pub(super) fn whiten(bits: &mut [u8]) {
    let mut random = Random24(29_318);
    for bit in bits {
        *bit ^= (random.advance() >> 23) as u8;
    }
}

fn transition(state: usize, input: usize) -> (usize, usize) {
    let feedback = input ^ ((state >> 1) & 1) ^ (state >> 2);
    let parity = feedback ^ (state & 1) ^ (state >> 2);
    (((state << 1) & 7) | feedback, parity)
}

fn constituent(bits: impl IntoIterator<Item = u8>) -> (Vec<u8>, [[u8; 2]; 3]) {
    let mut state = 0;
    let mut parity = Vec::new();
    for bit in bits {
        let (next, output) = transition(state, usize::from(bit));
        state = next;
        parity.push(output as u8);
    }
    let tail = std::array::from_fn(|_| {
        let input = ((state >> 1) ^ (state >> 2)) & 1;
        let (next, output) = transition(state, input);
        state = next;
        [input as u8, output as u8]
    });
    (parity, tail)
}

const TAIL_BITS: usize = 12;

#[derive(Clone, Copy)]
enum ParitySchedule {
    Both,
    Alternating { group: usize },
}

impl ParitySchedule {
    // Section 3.3 of Saul St John's VARA HF coding measurements. The excess
    // after the information bits and dual tail includes parity and coded pad.
    fn for_record(info: usize, coded: usize) -> Option<Self> {
        let parity_budget = coded.checked_sub(info + TAIL_BITS)?;
        if info == 0 || parity_budget == 0 {
            return None;
        }
        if parity_budget == 2 * info {
            return Some(Self::Both);
        }
        let group = (info + parity_budget / 2) / parity_budget;
        if !matches!(group, 1 | 2 | 4 | 5) || !info.is_multiple_of(group) {
            return None;
        }
        let padding = parity_budget.checked_sub(info / group)?;
        match (group, padding) {
            (1 | 2, 0) | (4, 0..=4) | (5, 0..=5) => Some(Self::Alternating { group }),
            _ => None,
        }
    }

    fn systematic(self, index: usize) -> usize {
        match self {
            Self::Both => 3 * index,
            Self::Alternating { group } => index + index.div_ceil(group),
        }
    }

    // In each group the retained parity immediately follows the group's
    // first systematic bit. Its constituent alternates from group to group.
    fn parity(self, index: usize, systematic: usize) -> (Option<usize>, Option<usize>) {
        match self {
            Self::Both => (Some(systematic + 1), Some(systematic + 2)),
            Self::Alternating { group } if index.is_multiple_of(group) => {
                if (index / group).is_multiple_of(2) {
                    (Some(systematic + 1), None)
                } else {
                    (None, Some(systematic + 1))
                }
            }
            Self::Alternating { .. } => (None, None),
        }
    }
}

pub(super) fn encode(bits: &[u8], interleaver: &[usize], coded_len: usize) -> Option<Vec<u8>> {
    if bits.len() != interleaver.len() {
        return None;
    }
    let schedule = ParitySchedule::for_record(bits.len(), coded_len)?;
    let (first, first_tail) = constituent(bits.iter().copied());
    let (second, second_tail) = constituent(interleaver.iter().map(|&i| bits[i]));
    let mut output = vec![0; coded_len];
    for (i, &bit) in bits.iter().enumerate() {
        let systematic = schedule.systematic(i);
        output[systematic] = bit;
        let (p1, p2) = schedule.parity(i, systematic);
        if let Some(position) = p1 {
            output[position] = first[i];
        }
        if let Some(position) = p2 {
            output[position] = second[i];
        }
    }
    let tail_start = schedule.systematic(bits.len());
    for (i, (first, second)) in first_tail.into_iter().zip(second_tail).enumerate() {
        let start = tail_start + 4 * i;
        output[start..start + 4].copy_from_slice(&[first[0], first[1], second[0], second[1]]);
    }
    Some(output)
}

// Max-log-MAP on the terminated eight-state trellis. Positive metrics favor 1.
fn extrinsic(symbols: &[[f64; 2]], prior: &[f64]) -> Vec<f64> {
    let mut forward = vec![[f64::NEG_INFINITY; 8]; symbols.len() + 1];
    forward[0][0] = 0.0;
    let branch = |i: usize, input: usize, parity: usize| {
        (symbols[i][0] + prior.get(i).copied().unwrap_or(0.0)) * input as f64
            + symbols[i][1] * parity as f64
    };
    for i in 0..symbols.len() {
        for state in 0..8 {
            for input in 0..2 {
                let (next, parity) = transition(state, input);
                let metric = forward[i][state] + branch(i, input, parity);
                forward[i + 1][next] = forward[i + 1][next].max(metric);
            }
        }
    }

    let mut output = vec![0.0; prior.len()];
    let mut backward = [f64::NEG_INFINITY; 8];
    backward[0] = 0.0;
    for i in (0..symbols.len()).rev() {
        let mut previous = [f64::NEG_INFINITY; 8];
        let mut best = [f64::NEG_INFINITY; 2];
        for (state, metric) in previous.iter_mut().enumerate() {
            for (input, best_input) in best.iter_mut().enumerate() {
                let (next, parity) = transition(state, input);
                let path = backward[next] + branch(i, input, parity);
                *metric = metric.max(path);
                *best_input = best_input.max(forward[i][state] + path);
            }
        }
        backward = previous;
        if i < output.len() {
            output[i] = best[1] - best[0] - symbols[i][0] - prior[i];
        }
    }
    output
}

pub(super) fn decode<T>(
    coded: &[f64],
    interleaver: &[usize],
    check: impl Fn(&[u8]) -> Option<T>,
) -> Option<T> {
    let size = interleaver.len();
    let schedule = ParitySchedule::for_record(size, coded.len())?;
    if coded.iter().any(|cell| !cell.is_finite()) {
        return None;
    }
    let hard_bits: Vec<_> = (0..size)
        .map(|i| u8::from(coded[schedule.systematic(i)] > 0.0))
        .collect();
    if let Some(frame) = check(&hard_bits) {
        return Some(frame);
    }

    let mut first = Vec::with_capacity(size + 3);
    let mut second = Vec::with_capacity(size + 3);
    for (i, &source) in interleaver.iter().enumerate() {
        let systematic = schedule.systematic(i);
        let (p1, p2) = schedule.parity(i, systematic);
        first.push([coded[systematic], p1.map_or(0.0, |p| coded[p])]);
        second.push([
            coded[schedule.systematic(source)],
            p2.map_or(0.0, |p| coded[p]),
        ]);
    }
    // The post-tail alignment bits carry no trellis observations.
    let tail_start = schedule.systematic(size);
    for tail in coded[tail_start..tail_start + TAIL_BITS].as_chunks::<4>().0 {
        first.push([tail[0], tail[1]]);
        second.push([tail[2], tail[3]]);
    }

    let mut prior = vec![0.0; size];
    let mut bits = hard_bits;
    for _ in 0..8 {
        let first_output = extrinsic(&first, &prior);
        let second_prior: Vec<_> = interleaver.iter().map(|&i| first_output[i]).collect();
        let second_output = extrinsic(&second, &second_prior);
        for (i, &source) in interleaver.iter().enumerate() {
            prior[source] = second_output[i];
            bits[source] = u8::from(first[source][0] + first_output[source] + prior[source] > 0.0);
        }
        if let Some(frame) = check(&bits) {
            return Some(frame);
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn crc_matches_genibus_check_value() {
        assert_eq!(crc(b"123456789"), 0xd64e);
    }

    #[test]
    fn transmitted_parity_and_termination_match_register_traces() {
        let bits: Vec<_> = b"10101110001101000101".iter().map(|b| b - b'0').collect();
        let interleaver: Vec<_> = (0..bits.len()).rev().collect();
        // Direct (13,15) shift-register traces for the input and its reverse,
        // sampled in wire order. The two final register states give the same
        // dual tail at every rate.
        for body in [
            "111011100000101111100011000000100101011100010011000111001100",
            "1101100010111001000010110110010100110010",
            "110100101100000101011000001011",
            "1101011110000110110000101",
            "110101111000101010010101",
        ] {
            let expected: Vec<_> = body
                .bytes()
                .chain("101110001100".bytes())
                .map(|b| b - b'0')
                .collect();
            assert_eq!(encode(&bits, &interleaver, expected.len()), Some(expected));
        }
    }

    #[test]
    fn ofdm_codewords_through_level_14_match_kestrel() {
        use sha2::{Digest, Sha256};

        // sstjohn/hfmodem f6b6cf4e07eac6f5d33b631b94b048847bac3658,
        // hfmodem.kestrel.coding.turbo.encode_punctured(bits, permutation, coded).
        // SHA-256 covers the returned codeword in natural order, one byte (0 or
        // 1) per bit, including termination and padding, before channel interleaving.
        #[rustfmt::skip]
        const RECORDS: &[(usize, usize, &str)] = &[
            // BW500 levels 7–13, in order.
            (1578, 3168, "061e4616c4df6368275dc0c80d53af22752d3a749ebe59499725bfb99b68b02f"),
            (2104, 3168, "bb0ba502c157354829e92c86edf4c3b25edf031d031f1c8ba78931392f9feb5a"),
            (2524, 3168, "dfd6fcc9a3c60b624aeb76c383ba1c359a8bd8b88a21d56a0a270c18e605396a"),
            (3160, 4752, "52ca1b98daf44a41534bb94c3bbe812567e641283cd8d2e066cc9ca8e9a5d7b8"),
            (3792, 4752, "fdb33353f07863d91553d80a4bd5d70733caa9231537a088fc2a021a5719333c"),
            (4755, 5720, "00ffa91f38948ab38e226f2285e97afeb3cb34c57f737655232f94489a6af29f"),
            (5708, 7150, "174c9d668dfd8f062bbf9fb43495a3165876473b10cb02b3e97a0f44e7b8d40b"),
            // BW2300 levels 10–14, in order.
            (7197, 14406, "9acc6a0c2f6eabcc20ce7dc8d7f500055d3dab22b161228619b570c2f8f979bd"),
            (9596, 14406, "1a7eb0ee3cd0acb78f7c2a662d118c0c2e2a436bd3697190eaea42dfb30e3552"),
            (11512, 14406, "cb09484eb175f4495098b2dc5fa7116a5ebba7801e9616e8cd8b5c247a8a5f91"),
            (14398, 21609, "73c9b336f86c7f16967bd6c47555ceb5192cea47273af15f78c46f0fe25273a7"),
            (17276, 21609, "bf1303b1125464f61c127eccfc4fd06be84181c2944f108b4a2b7e447e8ccf67"),
            // BW2750 levels 11–14, in order.
            (8667, 17346, "ba99d69508fb9ab9b498a10ba62d502dc8a892f68f71e728c58f4274c2dc363b"),
            (11556, 17346, "3d0088835c96d1289312c8c9ad37956d848710bdf7dc21ed113406c7ad91f911"),
            (13864, 17346, "3e0e10ec671d775facb056aa9bd90d8f916f93a64add839c122dc9933cb1e750"),
            (17338, 26019, "41fd7e043afe5ca31ad0fa82d7b7177a0e72890f51e01bdfcf929537a9baa483"),
        ];
        for &(info, coded, expected) in RECORDS {
            let bits: Vec<_> = (0..info)
                .map(|i| (((i * 57 + 43) ^ (i >> 4) ^ (i >> 7)) & 1) as u8)
                .collect();
            let permutation: Vec<_> = (0..info).rev().collect();
            let word = encode(&bits, &permutation, coded).unwrap();
            assert_eq!(
                format!("{:x}", Sha256::digest(word)),
                expected,
                "N={info}, coded={coded}"
            );
        }
    }

    #[test]
    fn parity_repairs_wrong_hard_decisions_at_each_rate() {
        // BW500 L1, L7, L8, L9, L12, then BW2300 L12 (four post-tail pad bits).
        for (info, coded, group, padding) in [
            (96, 300, 0, 0),
            (1578, 3168, 1, 0),
            (2104, 3168, 2, 0),
            (2524, 3168, 4, 1),
            (4755, 5720, 5, 2),
            (11512, 14406, 4, 4),
        ] {
            let bits: Vec<_> = (0..info)
                .map(|i| (((i * 7) ^ (i >> 2)) & 1) as u8)
                .collect();
            let interleaver = Random24(12_600_710).permutation(info);
            let encoded = encode(&bits, &interleaver, coded).unwrap();
            assert_eq!(encoded[coded - padding..], vec![0; padding]);
            let mut received: Vec<_> = encoded
                .into_iter()
                .map(|bit| f64::from(bit) * 2.0 - 1.0)
                .collect();
            // Make padding look overwhelmingly like ones; it must never enter
            // either constituent's terminated trellis.
            received[coded - padding..].fill(1e6);
            for i in [0_usize, 14, 39, 71, 90] {
                let position = if group == 0 {
                    3 * i
                } else {
                    i + i.div_ceil(group)
                };
                received[position] *= -0.25;
            }
            assert_eq!(
                decode(&received, &interleaver, |result| {
                    (result == bits).then_some(())
                }),
                Some(()),
                "failed to decode N={info}, coded={coded}"
            );
        }
    }

    #[test]
    fn rejects_unsupported_coding_dimensions_before_reading_cells() {
        let interleaver: Vec<_> = (0..96).collect();
        for coded in [0, 96, 108, 140, 205, 299, 301] {
            assert!(encode(&[0; 96], &interleaver, coded).is_none());
            assert!(decode(&vec![1.0; coded], &interleaver, |_| Some(())).is_none());
        }
    }
}
