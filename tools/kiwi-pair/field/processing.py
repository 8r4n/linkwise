"""Offline pilot acquisition, joint ambiguity checks and voltage combination."""
from itertools import combinations

import numpy as np
from scipy.ndimage import maximum_filter1d
from scipy.signal import fftconvolve, firwin

import jointcaf
from clockrx import audio, rotate
from field_l1 import N, WINDOW
from pair import FS

PAD = (WINDOW - N) // 2
BINS = np.rint(np.fft.fftfreq(N) * N).astype(int)
BAND = (BINS * FS >= -250*N) & (BINS * FS < 250*N)


def band(x):
    """Rectangular DFT passband [-250, 250) Hz over the 5.376 s frame."""
    f = np.fft.fft(x, axis=-1)
    f[..., ~BAND] = 0
    return np.fft.ifft(f, axis=-1)


def power(x):
    return np.mean(np.abs(x)**2, axis=-1)


def detect(x):
    """5 ms guard-band blocks, 12 dB over the site's calibration median."""
    taps = firwin(121, [700, 2200], pass_zero=False, fs=FS)
    guard = fftconvolve(x, taps[None, None, :], mode="same", axes=-1)
    energy = power(guard.reshape(*x.shape[:2], -1, 30))
    ref = np.median(energy[1:3], axis=(0, 2))
    if np.any(ref <= 0):
        raise ValueError("empty guard-band calibration")
    # Pad each flagged interval by 10 ms to allow for filter settling.
    active = energy > ref[None, :, None] * 10**1.2
    return np.repeat(maximum_filter1d(active.astype("u1"), size=5, axis=-1) > 0,
                     30, axis=-1)


def extract(x, modem, sites, blank):
    mask = detect(x) if blank else np.zeros(x.shape, bool)
    clips = np.where(mask, 0, x)
    powers = power(band(clips[:, :, PAD:PAD+N]))
    if np.any(powers <= 0):
        raise ValueError("no usable event or background support after filtering")
    cal = powers[1:3].mean(axis=0)
    scale = .01 / np.sqrt(cal)
    normalized = (clips * scale[None, :, None]).astype("c8")
    fits = [modem.search(z) for z in normalized[0]]
    for f in fits:
        if not 8 <= f["start"] <= WINDOW - N - 8 or f["amp"] <= 0:
            raise ValueError("pilot timing on search boundary or no pilot energy")
    aligned = np.array([[rotate(z, f, N) for z, f in zip(row, fits)]
                        for row in normalized])

    # These field observations retained the original pilot fits in every pair.
    # A changed lobe would require a different acquisition analysis.
    checks = {}
    for a, b in combinations(range(len(sites)), 2):
        pair = sites[a] + "+" + sites[b]
        info, y = jointcaf.joint(modem, normalized[0, [a, b]], [fits[a], fits[b]])
        if info["lobes"] != [0, 0]:
            raise ValueError(f"ambiguous pilot solution in pair {pair}: {info['lobes']}")
        w = info["weight_a"]
        if not np.allclose(w*aligned[0, a] + (1-w)*aligned[0, b], y, atol=2e-6):
            raise ValueError("inconsistent joint waveform")
        checks[pair] = dict(peak=info["peak"], lobes=info["lobes"])
    starts = [int(round(f["start"])) for f in fits]
    lost = np.any(np.stack([mask[:, i, k:k+N] for i, k in enumerate(starts)]), axis=0)
    levels = 10*np.log10(powers[1:] / cal)
    info = dict(scale=scale.tolist(), fits=fits, caf=checks,
                removed_ms=(mask.sum(axis=2) / FS * 1000).tolist(),
                background_db=levels.tolist(),
                unstable_background=[s for i, s in enumerate(sites)
                                     if np.max(abs(levels[:, i])) > 3])
    return aligned, info, lost


def pilot_channels(event, m):
    k = np.arange(m.symbol)
    z = event.reshape(len(event), -1, m.symbol)[:, m.symbols]
    mixed = z * 1j * np.exp(-2j*np.pi*m.offsets[:, None]*k[None, :] / m.symbol)
    pilots = np.mean(mixed[:, :, 16:-16], axis=-1)
    mid = (m.symbols + .5)*m.symbol - .5
    return pilots, np.array([np.interp(np.arange(N), mid, p) for p in pilots])


def weights(aligned, modem, fits, sites):
    """Use pilots and the two dedicated calibration windows only."""
    count = len(sites)
    amp = np.array([f["amp"] for f in fits])
    pilots, tracked = pilot_channels(aligned[0], modem)
    train = band(aligned[1:3]).transpose(1, 0, 2).reshape(count, -1)
    cov = (train @ train.conj().T) / train.shape[1]
    load = .10 * np.trace(cov).real / count
    for size in range(1, count + 1):
        for group in combinations(range(count), size):
            indices = list(group)
            name = "+".join(sites[i] for i in group)

            def expand(tag, coefficients):
                w = np.zeros((count, coefficients.shape[1]), dtype="c16")
                w[indices] = coefficients
                return tag + "/" + name, w

            if size == 1:
                yield expand("single", np.ones((1, 1)))
            else:
                h = amp[indices]
                yield expand("mrc", (h/h.sum())[:, None])
                if count == 3:
                    yield expand("equal", np.full((size, 1), 1./size))
                    u = np.linalg.solve(cov[np.ix_(indices, indices)] + load*np.eye(size), h)
                    yield expand("mvdr", (u.conj()/np.abs(u).sum())[:, None])
                    mean = pilots[indices].mean(axis=-1)
                    var = power(pilots[indices] - mean[:, None])
                    v = mean.conj() / (var + cov.diagonal()[indices].real)
                    yield expand("reliability", (v/np.abs(v).sum())[:, None])
            if count == 3:
                u = tracked[indices].conj()
                yield expand("tracked", u/np.maximum(1.e-12, np.linalg.norm(u, axis=0,
                                                                             keepdims=True)))


def acquire(x, modem, sites, blank):
    aligned, info, lost = extract(x, modem, sites, blank)
    outputs = {}
    for tag, w in weights(aligned, modem, info["fits"], sites):
        z = np.sum(aligned * w[None, :, :], axis=1)
        decision = modem.decode(audio(z[0].astype("c8")))
        fixed = [[float(v.real), float(v.imag)] for v in w[:, 0]] if w.shape[1] == 1 else None
        outputs[tag] = z, decision, fixed
    return info, outputs, lost
