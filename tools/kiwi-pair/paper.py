"""Rebuild the public BW500 technical report using Python's standard library.

    python3 -B tools/kiwi-pair/paper.py NEW_DIRECTORY

Only published tables and a local JPEG are inputs. This does not decode a
waveform. The dated observations in the prose are fixed study annotations.
"""
import argparse
import base64
import csv
import hashlib
import io
import json
import math
from collections import defaultdict
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "lab-notes/evidence/2026-12-27-bw500"
MAP = ROOT / "lab-notes/figures/bw500-california.jpg"
VISITS = ROOT / "docs/testing/data/ucsd-20261224-visits.csv"
EARLY, LATE = "18:21", "22:35"
PAIR, TRIO = "mrc/PARC+KPH3", "mrc/PARC+KPH3+W6REK"
STABLE = "reliability/PARC+KPH3+W6REK"
BEFORE, AFTER = (-21, -7), (7, 14, 21, 28)
ALL = BEFORE + AFTER
GROUPS = {"before": BEFORE, "after": AFTER, "pooled": ALL}
GROUPS.update({str(t): (t,) for t in ALL})
ARMS = {
    "flat/coherent": "Equal paths",
    "clocks/chirp": "Clocks · separate fits",
    "clocks/wwvb": "Clocks · WWVB",
    "followup/chirp": "Fresh · separate fits",
    "followup/joint": "Fresh · joint HF",
    "followup/wwvb": "Fresh · WWVB",
    "followup/perfect": "Fresh · known clocks",
}


def need(ok, detail):
    if not ok:
        raise ValueError(detail)


def dec(value, places=2, signed=False):
    sign = "+" if signed and value > 0 else ""
    return (sign + format(value, f".{places}f")).replace("-", "−")


def bench(rows):
    trials = defaultdict(dict)
    for row in rows:
        key = row["study"] + "/" + row["method"]
        level = float(row["input_db"])
        need(level not in trials[key] and math.isfinite(level), "Invalid or duplicate level")
        need(int(row["events"]) == 100, "Expected 100 events at each level")
        counts = {k: int(row[k]) for k in ("a_exact", "b_exact", "combined_exact", "wrong")}
        need(all(0 <= n <= 100 for n in counts.values()), "Invalid count")
        trials[key][level] = counts
    need(trials.keys() == ARMS.keys(), "Unexpected simulation arms")
    result = {}
    for key, levels in trials.items():
        grid = sorted(levels)
        need(len(grid) == (13 if key == "flat/coherent" else 14), "Incomplete sweep")
        crossing = {}
        for arm in ("a_exact", "b_exact", "combined_exact"):
            passing = [v for v in grid if all(levels[u][arm] >= 95 for u in grid if u >= v)]
            need(passing and passing[0] != grid[0], "Unbracketed threshold")
            crossing[arm] = passing[0]
        single = min(crossing["a_exact"], crossing["b_exact"])
        result[key] = dict(levels={str(v): levels[v] for v in grid},
                           single_db=single, combined_db=crossing["combined_exact"],
                           gain_db=single - crossing["combined_exact"])
    return result


def field(rows):
    samples = defaultdict(lambda: defaultdict(dict))
    errors = {}
    for row in rows:
        group = row["utc"] + "/" + row["treatment"]
        key = row["method"] + "/" + row["sites"]
        t = int(row["offset_s"])
        by_time = samples[group][key]
        need(t not in by_time, "Duplicate background offset")
        pair = float(row["net_power"]), float(row["background_power"])
        need(all(math.isfinite(x) and x > 0 for x in pair), "Invalid power")
        by_time[t] = pair
        if row["utc"] == LATE:
            error = float(row["rms_error_pct"])
            need(error > 0 and math.isfinite(error) and errors.setdefault(key, error) == error,
                 "Inconsistent waveform error")
    expected = {EARLY + "/raw": 3, LATE + "/raw": 11, LATE + "/blank": 11,
                LATE + "/common_support": 11}
    need({k: len(v) for k, v in samples.items()} == expected, "Incomplete field data")
    result = {}
    for group, outputs in samples.items():
        result[group] = {}
        for window, times in GROUPS.items():
            scores = {}
            for key, by_time in outputs.items():
                need(set(by_time) == set(ALL), "Missing or unexpected offset")
                signal, noise = zip(*(by_time[t] for t in times))
                scores[key] = 10 * math.log10(math.fsum(signal) / math.fsum(noise))
            best = max((k for k in scores if k.startswith("single/")), key=scores.get)
            result[group][window] = dict(
                best=best, snr_db={k: round(v, 9) for k, v in scores.items()},
                gain_db={k: round(v - scores[best], 9) for k, v in scores.items()})
    sndr = {k: round(-20 * math.log10(v / 100), 9) for k, v in errors.items()}
    return dict(windows_s=GROUPS, estimates=result, rms_error_pct=errors, sndr_db=sndr)


def read_data():
    files = {path: path.read_bytes() for path in
             (MAP, VISITS, EVIDENCE / "bench.csv", EVIDENCE / "field.csv")}

    def read(path, count):
        rows = list(csv.DictReader(io.StringIO(files[path].decode("utf-8"))))
        need(len(rows) == count, f"Unexpected row count for {path.name}")
        return rows

    visits = read(VISITS, 6)
    hits = [r["utc"] for r in visits if r["live_exact"] == "True"]
    need(hits == ["1825", "1946"], "Recheck the December 24 narrative")
    data = dict(study="Linkwise BW500 · December 2026",
                input_sha256={p.relative_to(ROOT).as_posix(): hashlib.sha256(b).hexdigest()
                              for p, b in files.items()},
                ucsd_20261224=dict(visits=len(visits), exact_utc=hits),
                bench_20261227=bench(read(EVIDENCE / "bench.csv", 97)),
                field_20261227=field(read(EVIDENCE / "field.csv", 216)))
    return data, base64.b64encode(files[MAP]).decode("ascii")


CSS = """
:root{--paper:#f7f1e6;--ink:#192b2a;--sea:#00655d;--plum:#584574;--rust:#96391c;
--muted:#445753;--rule:#bbb9ac;--track:#e1dcd0}
*{box-sizing:border-box}
body{background:var(--paper);color:var(--ink);font:17px/1.52 system-ui,sans-serif;margin:0}
main{max-width:960px;margin:auto;padding:0 4% 3rem}
section{border-top:3px solid;margin-top:2rem;padding-top:.85rem}
header,.label{font-size:.75rem;font-weight:700;text-transform:uppercase;letter-spacing:.085em}
header,.head,nav{display:flex;flex-wrap:wrap;justify-content:space-between;gap:.55rem}
header{color:var(--sea);border-bottom:1px solid var(--rule);padding-bottom:.75rem}
nav{gap:1rem;margin:1rem 0;justify-content:flex-start;font-size:.92rem}
a{color:var(--sea);text-underline-offset:.22em}
a:focus-visible{outline:3px solid var(--rust);outline-offset:4px}
h1,h2,h3,.num{font:400 2.6em/1.07 Georgia,serif;letter-spacing:-.026em;margin:1.3rem 0 .65rem}
h1{font-size:clamp(2.3rem,5.2vw,3.8rem);text-wrap:balance}h2{font-size:clamp(1.95rem,4vw,2.8rem)}
h3{font-size:1.53em}.num{font-size:clamp(1.62rem,4vw,2.5rem);margin:.3rem 0;color:var(--sea)}
p{margin:.5rem 0 1rem}.deck{font-size:1.13em}.duo{display:grid;gap:1.4rem;grid-template-columns:repeat(2,minmax(0,1fr))}
.stat{border-top:2px solid var(--sea);padding-top:.2rem;font-size:.94em}
figure{margin:1.3rem 0}img{width:100%;display:block;height:auto}
small,figcaption,.caption{display:block;color:var(--muted);font-size:.85em;margin-top:.55rem}
aside{background:#fffaf1;border-left:4px solid var(--rust);padding:.8rem 1rem;margin:1.3rem 0}
table{width:100%;font-variant-numeric:tabular-nums;border-collapse:collapse;font-size:.9em;margin-top:1rem}
caption{text-align:left;color:var(--muted);font-size:.93em;font-weight:600;margin-bottom:.5rem}
td,th{text-align:right;border-bottom:1px solid var(--rule);padding:.5rem .35rem}
th:first-child{text-align:left}tbody th{font-weight:450}
.hi{background:#e1ebe3}.hi th,.hi td{font-weight:700}
.grid{font-variant-numeric:tabular-nums;font-size:.9em}
.track{position:relative;height:.77rem;margin:.28rem 0 .9rem;background:var(--track)}
.track i{position:absolute;height:100%;background:var(--sea)}
.track i.alt{background:var(--plum)}.track i.loss{background:var(--rust)}
.track b{position:absolute;top:-2px;bottom:-2px;width:1px;background:var(--ink)}
.label{margin-bottom:.75rem;color:var(--muted)}
code{font-size:.92em;overflow-wrap:anywhere}
.checks{display:grid;grid-template-columns:repeat(6,1fr);gap:3px;font-size:clamp(.7rem,2.8vw,.94rem);font-variant-numeric:tabular-nums}
.checks div{display:flex;align-items:center;flex-direction:column;justify-content:flex-end}
.checks b{width:62%;background:var(--sea);order:2}.checks span{border-top:1px solid;text-align:center;width:100%;order:3}
.checks strong{order:1;color:var(--sea);margin-bottom:3px}
@media(max-width:660px){
body{font-size:16px}main{padding:0 16px 2rem}nav{gap:.8rem}
.duo{grid-template-columns:1fr;gap:.7rem}
table{font-size:clamp(.7rem,3.4vw,.88rem)}td,th{padding:.42rem .22rem}
header{font-size:.7rem}.head{gap:.3rem}aside{padding:.8rem}
}
@page{size:A4 portrait;margin:20mm 21mm}
@media print{
*{print-color-adjust:exact;-webkit-print-color-adjust:exact}
body{font-size:10pt;line-height:1.3}.extended{display:none}main{padding:0;max-width:none}
section{break-before:page;margin:0;padding-top:6pt}section:first-child{break-before:auto}
figure,table,aside,.duo{break-inside:avoid}nav{display:none}
.duo{grid-template-columns:1fr 1fr;gap:16pt}
header,.label{font-size:8pt}.checks{font-size:9pt}h1,h2,h3{margin:11pt 0 5pt}h1{font-size:25pt;text-wrap:balance}h2{font-size:21pt}
h3{font-size:14pt}.num{font-size:20pt}p{margin:5pt 0 8pt}figure,aside{margin:8pt 0}aside{padding:6pt 9pt}
td,th{padding:3pt 2pt}table{font-size:9.3pt;margin:7pt 0}
.head{gap:2pt}.track{height:6pt;margin:2pt 0 7pt}.label{margin-bottom:5pt}
img{max-height:108mm;object-fit:contain}figcaption,small{margin-top:4pt}
}
"""


def bars(label, items, low, high, places, suffix, signed=False):
    """Visible captions and numbers carry the same information as the bars."""
    axis = 100 * (0 - low) / (high - low)
    html = [f'<div class="grid"><div class="label">{escape(label)}</div>']
    for name, value, color in items:
        need(low <= value <= high, f"Bar outside scale for {name}")
        end = 100 * (value - low) / (high - low)
        pos = f"left:{min(axis, end):.4f}%;width:{abs(end - axis):.4f}%"
        tick = f'<b style="left:{axis:.4f}%"></b>' if low < 0 else ""
        style = "loss" if value < 0 else color
        html.append(f'<div class="head"><span>{escape(name)}</span>'
                    f'<strong>{dec(value, places, signed)}{suffix}</strong></div>'
                    f'<div class="track" aria-hidden="true"><i class="{style}" '
                    f'style="{pos}"></i>{tick}</div>')
    return "".join(html) + "</div>"


def table(caption, columns, rows, highlighted=()):
    html = [f"<table><caption>{escape(caption)}</caption><thead><tr>"]
    html.extend(f'<th scope="col">{escape(c)}</th>' for c in columns)
    html.append("</tr></thead><tbody>")
    for i, (label, *values) in enumerate(rows):
        style = ' class="hi"' if i in highlighted else ""
        html.append(f'<tr{style}><th scope="row">{escape(label)}</th>')
        html.extend(f"<td>{escape(v)}</td>" for v in values)
        html.append("</tr>")
    return "".join(html) + "</tbody></table>"


def render(data, image):
    trials = data["bench_20261227"]
    plots = data["field_20261227"]
    field_scores = plots["estimates"]
    early = field_scores[EARLY + "/raw"]
    pair = early["before"]
    late = field_scores[LATE + "/blank"]
    pooled = late["pooled"]
    snr = pooled["snr_db"]
    sndr = plots["sndr_db"]
    snr_gain = pooled["gain_db"][TRIO]
    sndr_gain = sndr[STABLE] - max(v for k, v in sndr.items() if k.startswith("single/"))
    pair_gain = pair["gain_db"][PAIR]
    hits = data["ucsd_20261224"]["exact_utc"]
    times = " and ".join(s[:2] + ":" + s[2:] for s in hits)
    visits = data["ucsd_20261224"]["visits"]
    levels = ("-16.0", "-15.5", "-15.0")
    joint = trials["followup/joint"]["levels"]
    need(pair["best"] == pooled["best"] == "single/KPH3", "Recheck strongest receiver")
    need(sndr["single/PARC"] == max(v for k, v in sndr.items() if k.startswith("single/")),
         "Recheck fidelity baseline")
    yield f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Coherent reception on 40 metres · Linkwise BW500</title>
<style>{CSS}</style></head>
<body><main><section id="study">
<header><span>Linkwise / BW500 field study</span><span>01 · 27 December 2026</span></header>
<nav aria-label="Report"><a href="#bench">Simulations</a><a href="#field">Field results</a>
<a href="#controls">Interference</a><a href="#methods">Methods</a></nav>
<h1>Can distant receivers recover a weaker message?</h1>
<p class="deck">Combining two simulated receivers recovered messages that both missed.
On the air, coherent combining improved signal-to-noise ratio (SNR) on two different frames.
Every receiver in those combinations had already decoded its frame.</p>
<div class="duo">
<div class="stat"><div class="num">{dec(pair_gain,3,True)} dB</div>
<strong>Two sites · 18:21 UTC</strong><br>Palomar and KPH compared with KPH alone.</div>
<div class="stat"><div class="num">{dec(snr_gain,2,True)} dB</div>
<strong>Three sites · 22:35 UTC</strong><br>Exploratory replay after filtering a background pulse.</div>
</div>
<figure><img width="2000" height="1440" alt="California relief. From the Julian town marker, Palomar ARC is 35 km away, UC San Diego 63 km, W6REK in San Jose 672 km and KPH at Point Reyes 800 km."
src="data:image/jpeg;base64,{image}">
<figcaption>The diamond marks Julian’s town reference. Circles identify public receiver
locations and the campus reference. Labels show approximate WGS84 ground distances.
Propagation paths were unmeasured. Relief from Mapzen Terrain Tiles using USGS 3DEP,
GMTED2010, SRTM, NOAA ETOPO1 and INEGI Continental Relief 2016. Boundaries from Natural Earth.</figcaption></figure>
<aside><strong>Evidence boundary.</strong> This report recalculates results from published summaries.
No private recordings are embedded. These observations cannot yet establish
better weak-signal delivery or a benefit from the WWVB time signal.</aside>
</section>"""

    thresholds = [(name, dec(r["single_db"], 1), dec(r["combined_db"], 1),
                   dec(r["gain_db"], 1, True)) for k, name in ARMS.items() for r in [trials[k]]]
    crossing = table("95% threshold in dB · lower input is better",
                     ["Study and method", "Best single", "Pair", "Gain"], thresholds, (4, 5))
    counts = []
    for name, key in [("Site A", "a_exact"), ("Site B", "b_exact")]:
        counts.append([name] + [str(joint[t][key]) for t in levels])
    for key, label in [("chirp", "Separate fits"), ("joint", "Joint HF"),
                       ("wwvb", "WWVB"), ("perfect", "Known clocks")]:
        arm = "followup/" + key
        counts.append([label]
                      + [str(trials[arm]["levels"][t]["combined_exact"]) for t in levels])
    count_table = table("Exact messages out of 100 at each per-site SNR · fresh events",
                        ["Output", "−16 dB", "−15.5 dB", "−15 dB"], counts, (3,))
    recovery = bars("Exact messages at −15 dB · 0 to 100",
                    [(name, int(n), "alt" if i == 2 else "")
                     for i, (name, _, _, n) in enumerate(counts[:5])], 0, 100, 0, "/100")
    gains = bars("Threshold gain · −2 to +4 dB",
                 [(ARMS[k], trials[k]["gain_db"], "") for k in list(ARMS)[3:]],
                 -2, 4, 1, " dB", signed=True)
    wrong = trials["followup/perfect"]["levels"]["-16.5"]["wrong"]
    yield f"""<section id="bench">
<header><span>Linkwise / Level 2 simulation</span><span>02 · Independent clocks</span></header>
<h2>Alignment changed the outcome</h2>
<p>We modeled two paths carrying 23-byte Linkwise test messages in independent
noise. One hundred paired events per study were reused across input levels and
methods. The reference band was 300–3,300 Hz. Simulated clock errors reached
±20 ms, ±1 part per million in rate and ±0.020 parts per million per second in drift.</p>
{crossing}
<small>At the threshold and every stronger tested input, at least 95 of 100 messages matched exactly.
Gain equals the better single threshold minus the combined threshold. The grid spacing near
each crossing was 0.5 dB. These values measure a different quantity from the field SNR gains.</small>
<h3>A second look at the timing correction</h3>
<p>Separate pilot fits could select peaks roughly 5 Hz apart. On fresh events,
a joint cross-ambiguity search compared frequency and delay choices by
how well the two HF recordings agreed. It used neither decoder success nor
expected bytes to choose a fit.</p>
<figure><div class="duo">{recovery}{gains}</div>
<figcaption>Left of the zero tick indicates a loss. Both charts use the follow-up events.
WWVB here is a simulated timing signal.</figcaption></figure>
<div class="extended">{count_table}</div>
<aside><strong>Equal thresholds still allow differences.</strong> The joint and assisted
methods recovered {counts[3][2]} and {counts[4][2]} messages respectively at −15.5 dB.
Even the perfect-clock control produced {wrong} wrong output at −16.5 dB.
These trials cannot qualify unattended delivery.</aside></section>"""

    outputs = [("Palomar ARC", "single/PARC"), ("KPH #3", "single/KPH3"),
               ("W6REK", "single/W6REK"), ("Trio · maximum ratio", TRIO),
               ("Trio · pilot stability", STABLE)]
    signal_plot = bars("SNR · 0 to 25 dB", [(name, snr[key], "") for name, key in outputs],
                       0, 25, 2, " dB")
    error_plot = bars("SNDR · −1 to 15 dB", [(name, sndr[key], "alt") for name, key in outputs],
                      -1, 15, 2, " dB")
    pair_levels = pair["snr_db"]
    gain_two = pooled["gain_db"][PAIR]
    yield f"""<section id="field">
<header><span>Linkwise / Level 1 field observations</span><span>03 · 7.098 MHz</span></header>
<h2>Three transmissions, three outcomes</h2>
<p>On 24 December, UC San Diego (UCSD) recovered two exact live frames at
{times} UTC among {visits} selected visits across two bands. The comparison
included early stops and different drive settings. It cannot estimate a delivery rate.</p>
<p>On 27 December each time below marks a playback request for a separate
5.376 s transmission. Only GPS-tagged complex samples entered the combinations.
The independent UCSD audio feed lacked verified absolute timing. Radiated
onset and output power were unmeasured.</p>
<h3>18:21 UTC · Both sites decoded</h3>
<p>Palomar ARC measured {dec(pair_levels["single/PARC"],3)} dB and KPH #3 measured
{dec(pair_levels["single/KPH3"],3)} dB. Their coherent sum reached
{dec(pair_levels[PAIR],3)} dB in 500 Hz. The gain over KPH was
<strong>{dec(pair_gain,3,True)} dB</strong> using the earlier background and
{dec(early["after"]["gain_db"][PAIR],3,True)} dB using the later background.
UCSD decoded once. Both 60 kHz references failed the phase stability check.
The field effect of WWVB remains unknown. Later visits recorded HF alone.</p>
<h3>21:56 UTC · Eastern survey</h3>
<p>UCSD decoded the frame. W9AD, KT4RS and K2ZN missed it individually, in every pair
and together. The visit ended with a capture fault after the data step.
Review of the intact interval supports <strong>no numerical gain estimate</strong>.</p>
<h3>22:35 UTC · California replay</h3>
<p>All three GPS receivers decoded the message. UCSD returned no frame.
Two sites failed the background stability screen. The exploratory results below
use six windows after pulse blanking. We compare the untreated background below.</p>
<figure><div class="duo">{signal_plot}{error_plot}</div>
<figcaption>Each bar starts at zero. SNR compares the coherent signal with nearby
background. Signal-to-noise-and-distortion ratio (SNDR) uses waveform error
during the message. KPH led on SNR. Palomar reproduced the waveform more faithfully.</figcaption></figure>
<aside>Maximum-ratio combining gained <strong>{dec(gain_two,2,True)} dB</strong> over KPH
with Palomar. Adding W6REK contributed {dec(snr_gain-gain_two,2,True)} dB.
Weighting stable pilots more heavily improved SNDR by <strong>{dec(sndr_gain)} dB</strong>
over Palomar. The gains use different weights and cannot be added.</aside></section>"""

    rows = []
    for title, mode, group in [
        ("Before · untreated", "raw", "before"), ("Before · blanked", "blank", "before"),
        ("After · untreated", "raw", "after"), ("All · untreated", "raw", "pooled"),
        ("All · blanked", "blank", "pooled"), ("All · common times", "common_support", "pooled")
    ]:
        case = field_scores[LATE + "/" + mode][group]
        best = case["best"]
        name = {"single/KPH3": "KPH", "single/PARC": "Palomar", "single/W6REK": "W6REK"}[best]
        rows.append([title, name + " " + dec(case["snr_db"][best]),
                     dec(case["snr_db"][TRIO]), dec(case["gain_db"][TRIO], 2, True)])
    controls = table("Maximum-ratio combining in 500 Hz · all values in dB",
                     ["Background", "Best single", "Trio", "Gain"], rows, (2, 4))
    deltas = [late[str(t)]["gain_db"][TRIO] for t in ALL]
    checks = "".join(f'<div><b style="height:{gain*39:.3f}px"></b>'
                     f'<strong>{dec(gain,2,True)}</strong><span>{dec(t,0,True)} s</span></div>'
                     for t, gain in zip(ALL, deltas))
    yield f"""<section id="controls">
<header><span>Linkwise / Sensitivity check</span><span>04 · One California frame</span></header>
<h2>A pulse changed the noise estimate</h2>
<p>The background window 21 s before the message midpoint breached
the ±3 dB stability limit at KPH and W6REK. The original survey excluded both. A single
128 ms block held 95% and 80% of the window energy at the two sites. Its source is unknown.</p>
<p>After observing the disturbance, we tested a guard-band detector at offsets of 700–2,200 Hz.
It flagged 5 ms blocks 12 dB above the calibration median. With 10 ms padding per side,
blanking removed 75 ms at KPH and 70 ms at W6REK. <strong>The message itself
was unchanged.</strong> The common-times check excluded the affected interval
at all sites with a further 10 ms margin per side.</p>
{controls}
<figure><div class="label">Gain in dB per window after blanking · time from frame midpoint</div>
<div class="checks">{checks}</div>
<figcaption>Bars start at zero. Every window reuses the same message. The span
from {dec(min(deltas),2,True)} to {dec(max(deltas),2,True)} dB measures sensitivity to background choice.
The four later windows required no blanking.</figcaption></figure>
<h3 id="methods">From recordings to public summaries</h3>
<p>Calibration windows were centered at −28 and −14 s. The fit used 26 pilots per site
for delay, frequency, drift and phase. All three pairwise ambiguity checks agreed with those fits. The scorer compared the interiors of 100 data symbols with the known waveform.</p>
<p>Each window’s net power is the message projection power less the corresponding
background projection power. Compute SNR as 10 log₁₀(Σ net power / Σ background power).
Subtract the best individual SNR under the same conditions before rounding.
SNDR is −20 log₁₀ of fractional RMS waveform error.</p>
<small>Inputs are <code>bench.csv</code>, <code>field.csv</code> and
<code>ucsd-20261224-visits.csv</code>. California replay net powers were reconstructed
from existing SNR and background values. This checks summary arithmetic.
The dated lab notes supply deployment, timing and interference observations.
The companion <code>figure-data.json</code> records the computed values and input hashes.</small>
<aside><strong>Replication criteria.</strong> Freeze eligibility, fitting and weights
before testing independent weak frames. Compare the sum with each site and success at
any site. Record rescued frames, losses, wrong outputs and exclusions. Score WWVB
only when both timing records qualify.</aside>
</section></main></body></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, metavar="NEW_DIRECTORY")
    args = parser.parse_args()
    data, image = read_data()
    page = "\n".join(render(data, image)) + "\n"
    numbers = json.dumps(data, indent=2, sort_keys=True, allow_nan=False, ensure_ascii=False)
    args.directory.mkdir(parents=True, exist_ok=False)
    (args.directory / "index.html").write_bytes(page.encode("utf-8"))
    (args.directory / "figure-data.json").write_bytes((numbers + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
