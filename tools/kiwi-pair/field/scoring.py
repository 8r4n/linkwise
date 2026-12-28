"""Score after acquiring and decoding all branches without the reference."""
import numpy as np
from scipy.signal import resample_poly

from field_l1 import N
from inputs import OFFSETS, parse_wav
from processing import band

EVAL = {"pre": [3, 4], "post": [5, 6, 7, 8], "pooled": list(range(3, 9)),
        **{str(OFFSETS[i]): [i] for i in range(3, 9)}}


def reference(modem, data):
    pcm = parse_wav(data)
    expected = modem.decode(np.ascontiguousarray(pcm[4096:]))
    if not expected:
        raise ValueError("reference failed native decoder")
    template = modem.encode(expected)
    scale = np.vdot(template.astype(float), pcm) / np.vdot(template.astype(float), template)
    if scale <= 0 or np.max(abs(template * scale - pcm)) > 3/32768:
        raise ValueError("reference does not match regenerated native symbols")
    t = np.arange(8*N) / 48000.
    base = resample_poly(2 * pcm * np.exp(-2j*np.pi*1500*t), 1, 8)
    use = np.ones((N // modem.symbol, modem.symbol), bool)
    use[modem.symbols] = False
    use[:, :16] = use[:, -16:] = False
    return band(base), use.ravel(), expected


def project(z, model, use, lost):
    # Same corrections and fitting mask for each matched background window.
    matched, total = [], []
    for yr, mr in zip(band(z), lost):
        idx = use & ~mr
        y, t = yr[idx], model[idx]
        norm = len(y) * np.vdot(t, t).real
        if norm <= 0:
            raise ValueError("empty retained data window")
        matched.append(float(abs(np.vdot(t, y))**2 / norm))
        total.append(float(np.mean(abs(y)**2)))
    pm, energy = np.array(matched), np.array(total)
    snr = {}
    for key, idx in EVAL.items():
        signal = pm[0] - pm[idx].mean()
        noise = energy[idx].mean()
        if min(signal, noise) <= 0:
            raise ValueError("nonpositive net signal or noise power; no gain estimate")
        snr[key] = float(10*np.log10(signal/noise))
    residual = energy[0] - pm[0]
    if residual <= 0:
        raise ValueError("nonpositive residual power")
    return dict(snr_db=snr, sndr_db=float(10*np.log10(pm[0]/residual)),
                evm_pct=float(100*np.sqrt(residual/pm[0])),
                matched_power=matched, total_power=total)


def summarize(outputs, sites, basis, lost):
    model, use, expected = basis
    rows = {}
    for tag, (z, decision, fixed) in outputs.items():
        row = project(z, model, use, lost)
        row["decode"] = ("no_frame" if decision is None else
                         "exact" if decision == expected else "wrong")
        row["voltage_weights"] = fixed
        rows[tag] = row

    singles = ["single/" + site for site in sites]
    best = {k: max(singles, key=lambda tag: rows[tag]["snr_db"][k]) for k in EVAL}
    best_fidelity = max(singles, key=lambda tag: rows[tag]["sndr_db"])
    for row in rows.values():
        row["gain_db"] = {k: row["snr_db"][k] - rows[best[k]]["snr_db"][k] for k in EVAL}
        row["fidelity_gain_db"] = row["sndr_db"] - rows[best_fidelity]["sndr_db"]
    return dict(best_snr=best, best_sndr=best_fidelity, rows=rows,
                excluded_samples=(lost & use).sum(axis=1).tolist())
