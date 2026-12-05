"""Build tiny WAV files from the sample values asserted in Hound's unit tests."""

from pathlib import Path
import struct

out = Path("testsamples")
out.mkdir(exist_ok=True)


def chunk(kind, data):
    return kind + struct.pack("<I", len(data)) + data + bytes(len(data) % 2)


def write(name, samples, *, channels=1, rate=44100, bits=16, width=None,
          extended=False, extra=False, floating=False, zero_valid=False):
    width = width or (bits + 7) // 8
    align = channels * width
    code = 3 if floating else 1
    tag = 0xfffe if extended else code
    fmt = struct.pack("<HHIIHH", tag, channels, rate, rate * align, align, bits)
    if extended:
        # Hound's extensible writer chooses front centre for mono and L/R for stereo.
        fmt = fmt[:-2] + struct.pack("<HHHI", width * 8, 22,
                                     0 if zero_valid else bits, 4 if channels == 1 else 3)
        fmt += struct.pack("<IHH", code, 0, 0x10) + bytes.fromhex("800000aa00389b71")
    elif name == "nonstandard-01":
        # Original regression: a regular PCM tag with a 40-byte format header.
        fmt += bytes(24)
    elif name.startswith("waveformatex-"):
        fmt += bytes(2)
    if floating:
        audio = struct.pack("<" + "f" * len(samples), *samples)
    elif width == 1:
        audio = bytes(s + 128 for s in samples)
    elif bits == 24 and width == 4:
        audio = b"".join(struct.pack("<I", s & 0xffffff) for s in samples)
    else:
        audio = b"".join(s.to_bytes(width, "little", signed=True) for s in samples)
    body = b"WAVE" + chunk(b"fmt ", fmt)
    if extra:
        body += chunk(b"JUNK", b"0123")
    body += chunk(b"data", audio)
    (out / (name + ".wav")).write_bytes(chunk(b"RIFF", body))


mono = [2, -3, 5, -7]
stereo = mono + [11, -13, 17, -19]
wide = [-96, 23052, 8388607, -8360672]
longs = [19, -229373, 33587161, -2147483497]
floats = [2.0, 3.0, -16411.0, 1019.0]
for tag in ["pcmwaveformat", "waveformatex"]:
    write(tag + "-16bit-44100Hz-mono", mono)
    write(tag + "-16bit-44100Hz-mono-extra", mono, extra=True)
write("pcmwaveformat-8bit-44100Hz-mono", [19, -53, 89, -127], bits=8)
write("waveformatex-16bit-44100Hz-stereo", stereo, channels=2)
write("waveformatex-8bit-11025Hz-mono", [-128] * 4, rate=11025, bits=8)
write("waveformatex-ieeefloat-44100Hz-mono", floats, bits=32, floating=True)
write("waveformatextensible-ieeefloat-44100Hz-mono", floats, bits=32, floating=True, extended=True)
for tag in ["pcmwaveformat", "waveformatextensible"]:
    write(tag + "-24bit-4byte-48kHz-stereo", wide, rate=48000, channels=2, bits=24,
          width=4, extended=tag == "waveformatextensible")
write("waveformatextensible-24bit-192kHz-mono", [-17, 4194319, -6291437, 8355817],
      rate=192000, bits=24, extended=True)
write("waveformatextensible-32bit-48kHz-stereo", longs, rate=48000, bits=32, channels=2,
      extended=True)
write("nonstandard-01", [0, 0], bits=24)
write("nonstandard-02", longs, rate=48000, channels=2, bits=32, extended=True, zero_valid=True)
write("pop", mono)
