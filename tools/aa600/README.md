# Measure the EMCOMM III feed line with a RigExpert AA-600

Use this Linux utility beside the antenna system with the operator present.
It talks to the AA-600 only. It has no radio, tuner, or PTT commands.

## Before connecting

Read the [safety precautions on page 6](https://rigexpert.com/wp-content/uploads/2023/06/aa-600-1000-1400-manual-1.pdf#page=6).
Avoid lightning, static, nearby transmissions and DC on the coax. Power down
and isolate the radio and amplifier. Disconnect USB from the analyzer before
connecting coax. Ground the cable at the station grounding point. Attach the
deployed antenna coax directly to the analyzer, with the station tuner removed.
Then attach USB and select PC mode from the main menu with the up arrow.

Never use this instrument in a transmitter path, on a tee, or as an RF monitor.
The analyzer emits its own low-level test signal during a measurement.
Software cannot check the wiring or local conditions.

## Requirements and operation

Use Python 3.8 or newer on Linux with sysfs, the FTDI serial driver and
read/write permission on the analyzer port. Close other serial clients.
No packages or network are needed. The tool requires one FTDI 0403:6001
with product name RigExpert AA-600 and a matching VER response. Firmware
415 was tested at 38,400 baud with eight data bits, no parity and one stop bit.
The [manufacturer's protocol](https://old.rigexpert.com/data-exchange-with-rigexpert-antenna-analyzers/)
describes the frequency, span and FRX commands. Firmware 415 adds an OK
line to the version reply.

From the repository root, use this identification check first.

```sh
python3 -B tools/aa600/sweep.py
```

Expect the detected port, model and firmware. A timeout usually warrants
checking the screen for PC mode. No measurement runs without an explicit
isolated antenna flag. Use a new output directory for every invocation.

```sh
python3 -B tools/aa600/sweep.py --isolated-antenna sweep-01
```

This scans 7.000–7.300 and 14.000–14.350 MHz at 2 kHz spacing. It also
measures ±5 kHz around 7.1000 and 14.1065 MHz at 500 Hz spacing.
The wide scans contain 151 and 176 points. Each narrow scan contains 21.
For only the two narrow scans, run the following while still isolated.

```sh
python3 -B tools/aa600/sweep.py --isolated-antenna sweep-02 --centers-only
```

Each sweep requests OFF and checks the acknowledgment. After an error,
check the analyzer locally and turn it off. A failed link, process crash
or loss of power can prevent cleanup. When finished, switch off the
analyzer, unplug USB and remove the coax. Leave the transmitter isolated.

## Evidence and checks

The directory contains instrument.txt, one file of raw FRX rows per
completed scan preceded by a host UTC start timestamp, and impedance.csv
after all scans validate. Columns give the scan, frequency in Hz, series
resistance and reactance in ohms, and SWR for 50 ohms. Each reading uses
the magnitude of (Z − 50) / (Z + 50) as the reflection coefficient.
The USB cable, feed line, adapters and installation may affect readings.
There is no cable compensation, user calibration, RF power measurement
or test of radiation efficiency. The program rejects nonfinite impedance,
nonpositive resistance, missing samples and frequency errors over 1 Hz.
Preserve partial files separately if a run fails.

Run the following offline to check the firmware handshake, simulated
failure cleanup, computation, sample rejection and all eight recorded scans.

```sh
python3 -B -m unittest discover -s tools/aa600 -v
```
