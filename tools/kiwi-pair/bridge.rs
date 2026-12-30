// Included within the temporary copy of bw500.rs. All inputs have fixed
// dimensions checked by the Python caller. No keying, audio or network APIs.
use std::slice;

const BODY: usize = 23;
const NS: usize = 228 * 1024;
const BURST: usize = NS + 4096;
const BITS: usize = 204 * 3;
thread_local! {
    static LAB: (Mode,Vec<Tone>) = {
        let m = Mode::new(Level::Two);
        let t = m.tones();
        (m,t)
    };
}

// SAFETY: The caller provides 23 input bytes and BURST writable f32s.
#[unsafe(no_mangle)]
unsafe extern "C" fn render(src: *const u8, dst: *mut f32) {
    let raw = unsafe { slice::from_raw_parts(src, BODY) };
    let frame = Frame {
        payload: raw[..22].to_vec(),
        control: raw[22],
    };
    let samples = synthesize(Level::Two, &[frame]).unwrap();
    unsafe { slice::from_raw_parts_mut(dst, BURST) }.copy_from_slice(&samples);
}

// SAFETY: The caller provides 232 writable i32s. Unknown symbols are -1.
#[unsafe(no_mangle)]
unsafe extern "C" fn references(dst: *mut i32) {
    let bins = unsafe { slice::from_raw_parts_mut(dst, 232) };
    LAB.with(|(m, _)| {
        for (i, b) in bins[..m.lead].iter_mut().enumerate() {
            *b = (m.first_bin + (m.span / 2 + i) % m.span) as i32;
        }
        for (c, b) in m.columns.iter().zip(&mut bins[m.lead..]) {
            *b = match c {
                Column::Data(_) => -1,
                Column::Reference(k) => (m.first_bin + k) as i32,
            };
        }
    });
}

unsafe fn output(value: Option<Frame>, dst: *mut u8) -> i32 {
    let Some(frame) = value else { return 0 };
    let out = unsafe { slice::from_raw_parts_mut(dst, BODY) };
    out[..22].copy_from_slice(&frame.payload);
    out[22] = frame.control;
    1
}

// SAFETY: The caller provides the NS samples of one aligned DATA field
// and 23 writable bytes. The decoder receives no expected bytes.
#[unsafe(no_mangle)]
unsafe extern "C" fn recover(src: *const f32, dst: *mut u8) -> i32 {
    let samples = unsafe { slice::from_raw_parts(src, NS) };
    LAB.with(|(m, t)| unsafe { output(decode_aligned(m, t, samples), dst) })
}

// Reproduce the native max-power metric in wire order for the soft baseline.
// Its parity with decode_aligned is checked in the Python tests.
fn soft(m: &Mode, t: &[Tone], x: &[f32], gain: f64, buf: &mut [f64; BITS]) {
    let mut pos = m.channel.chunks_exact(3);
    for (col, s) in m.columns.iter().zip(x.chunks_exact(m.symbol)) {
        if let Column::Data(bins) = col {
            let norm = (energy(s) * m.symbol as f64 / 2.).max(f64::EPSILON);
            let p = bins.map(|k| t[k].power(s) / norm);
            for (bit, &index) in pos.next().unwrap().iter().enumerate() {
                let mut best = [0_f64; 2];
                for (i, &power) in p.iter().enumerate() {
                    let choice = (i >> (2 - bit)) & 1;
                    best[choice] = best[choice].max(power);
                }
                buf[index] += gain * (best[1] - best[0]);
            }
        }
    }
}

// SAFETY: Each source has NS readable f32s and dst has 23 writable bytes.
#[unsafe(no_mangle)]
unsafe extern "C" fn combine_bits(a: *const f32, b: *const f32, w: f64, dst: *mut u8) -> i32 {
    let a = unsafe { slice::from_raw_parts(a, NS) };
    let b = unsafe { slice::from_raw_parts(b, NS) };
    LAB.with(|(m, t)| {
        let mut coded = [0.0; BITS];
        soft(m, t, a, w, &mut coded);
        soft(m, t, b, 1. - w, &mut coded);
        let frame = coding::decode(&coded, &m.interleaver, |bits| m.unpack(bits));
        unsafe { output(frame, dst) }
    })
}

// The attended text-check mode uses 9 DATA bytes and one control octet.
// Keep a separate ABI so a level mismatch cannot overrun a caller's buffers.
thread_local! {
    static L1: (Mode, Vec<Tone>) = {
        let m = Mode::new(Level::One);
        let t = m.tones();
        (m, t)
    };
}

// SAFETY: The caller supplies 126 writable i32 bins.
#[unsafe(no_mangle)]
unsafe extern "C" fn references_l1(dst: *mut i32) {
    let bins = unsafe { slice::from_raw_parts_mut(dst, 126) };
    L1.with(|(m, _)| {
        for (i, b) in bins[..m.lead].iter_mut().enumerate() {
            *b = (m.first_bin + (m.span / 2 + i) % m.span) as i32;
        }
        for (c, b) in m.columns.iter().zip(&mut bins[m.lead..]) {
            *b = match c {
                Column::Data(_) => -1,
                Column::Reference(k) => (m.first_bin + k) as i32,
            };
        }
    });
}

// SAFETY: 10 readable bytes and 258048 writable f32 samples.
#[unsafe(no_mangle)]
unsafe extern "C" fn render_l1(src: *const u8, dst: *mut f32) {
    let raw = unsafe { slice::from_raw_parts(src, 10) };
    let frame = Frame { payload: raw[..9].to_vec(), control: raw[9] };
    let samples = synthesize(Level::One, &[frame]).unwrap();
    unsafe { slice::from_raw_parts_mut(dst, 126 * 2048) }.copy_from_slice(&samples);
}

// SAFETY: 253952 readable f32 data samples and 10 writable bytes.
#[unsafe(no_mangle)]
unsafe extern "C" fn recover_l1(src: *const f32, dst: *mut u8) -> i32 {
    let samples = unsafe { slice::from_raw_parts(src, 124 * 2048) };
    L1.with(|(m, t)| {
        let Some(frame) = decode_aligned(m, t, samples) else { return 0 };
        let out = unsafe { slice::from_raw_parts_mut(dst, 10) };
        out[..9].copy_from_slice(&frame.payload);
        out[9] = frame.control;
        1
    })
}
