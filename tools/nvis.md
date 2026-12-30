# Tree A NVIS radiation and link model

Run from the repository root with Python 3.8+ and nec2c 1.3 on Linux.
The script uses the standard library. Supply the executable path with
`--nec` if it is outside PATH. Each run requires a new output directory.

```sh
python3 tools/nvis.py /tmp/tree-a --bearing 249.7
```

The script runs 20 local solves and retains each NEC deck, output listing
and a combined pattern.csv. Check the solver listing on errors. A failed
run can leave partial files. Choose another directory for the next run.
There is no radio, receiver or network access.

## Antenna

The feed is 2.5 ft up. Twelve straight sections approximate a parabola
with sag solved to preserve the 73 ft radiator length over a 68 ft
horizontal span, ending 25 ft high at 045° true. The 25 ft return drops
vertically then runs at 015°. An ideal voltage source occupies the top
18 cm of the downlead. Use a 0.8 mm radius bare copper equivalent and
flat homogeneous Sommerfeld ground. See the [NEC ground limitations](https://www.nec2.org/part_3/secii.html).
There is no matching transformer, coax radiation, insulation, vegetation,
terrain slope or measured soil in this model.

The baseline uses relative permittivity 13 and conductivity 0.005 S/m.
The sweep includes (4, 0.001) and (25, 0.020). The physical return lies
on the ground. NEC-2 requires a raised surrogate. Test wire-axis heights
of 3, 10 and 25 cm with 10 cm as reference. Each cut spans 1–90° elevation
at 1° spacing. The reference also spans bearings every 5° starting at the
requested bearing. Density 2 doubles segmentation except at the source.
Compare gain in dBi relative to accepted power. Never use this ideal
wire-port impedance as an SWR prediction at the radio.

## Optional December link estimates

Build [ITURHFProp and its shared libraries](https://github.com/ITU-R-Study-Group-3/ITU-R-HF/tree/82017594a1c6cacfaa7e86954c4ae7b3a5825a3d)
with GCC and Make on Linux. Place the checkout at src in a new working
directory. Copy [the configuration](../docs/testing/data/nvis-december.in)
there as december.in. It uses public Julian and Atkinson Hall proxies.
Keep precise station locations in private copies. The model needs the
December ionospheric and noise data and P1239 file in src/P372/Data.
Set LINKWISE to the absolute path of the Linkwise repository.

```sh
make -C src/Linux all
export LD_LIBRARY_PATH="$PWD/src/P533/Linux:$PWD/src/P372/Linux"
for n in 25 75 125; do
  sed "s/^Path.SSN 25$/Path.SSN $n/" december.in > "ssn$n.in"
  src/ITURHFProp/Linux/ITURHFProp -s -c "ssn$n.in" "ssn$n.csv"
done
python3 "$LINKWISE/tools/nvis.py" combined --reports ssn25.csv ssn75.csv ssn125.csv
```

The shell loop replaces its own scenario files. Use the indicated order.
The parser expects 48 rows per file, UTC hours 1–24, 10 W (−20 dBkW),
0 dBi antennas, residential noise and 500 Hz bandwidth. Verify those
inputs separately since the report lacks those settings. The script adds
30 dB to convert Pr from dBW to dBm and adjusts both received power and
SNR by the modeled 83° transmit gain minus an assumed 3 dB feed and
matching loss. It writes 144 rows to december.csv with PST hours, median
values and SNR deciles. For a different transmitter power P in watts add
10 log10(P/10) dB. Treat hours as approximate windows.

The 83° approximation suits the main F2 hop. Check the elevation and mode
columns for other modes. Applying one gain to all modes is approximate.
No ground wave, diffraction, receiver-specific gain or decoder performance
is inferred. Sunspot numbers are sensitivity scenarios. The monthly model
cannot tell whether the path is open during a particular transmission.
