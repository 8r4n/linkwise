"""Compare independent codecs on a fixed local corpus. See README.md."""
import base64
import csv
import ctypes as c
import pathlib
import platform
import subprocess
import sys

if not __debug__:
    raise SystemExit("Run with assertions enabled")
helper = sys.argv[1] if len(sys.argv) > 1 else "./probe"
demo = ["Please repeat 3594.", "Copied 3594. 73!"]
short = [
    "73", "QSL", "R R", "Are you there?", "No copy, try again.",
    "Good evening from the coast. How is the weather?",
    "Will be back at 2315 UTC.", "Next check-in is in fifteen minutes.",
    "Can you send me that last line again? I missed the name.",
    "The quick brown fox jumps over the lazy dog.",
    "Roger, roger, roger. Thanks!", "Julián · café at noon? ☕",
]
longer = [
    "Clouds broke over the ridge around sunrise. We reached the lake at nine and saw two herons along the east bank. The trail is open all the way to the wooden bridge.",
    "The reading room is on the ground floor beyond the courtyard. Pick up a visitor pass by the front desk. A blue notebook, a pair of headphones and a spare pencil are in the third drawer. Please return them before the library closes.",
    "Several gardens on the north side have started growing tomatoes under glass. I spoke with a volunteer who keeps a weather diary and she showed me the weekly rainfall charts. Last month was unusually dry. The newest seedlings will need a little extra water until their roots reach deeper soil. Can you bring a watering can when you visit on Saturday?",
    "Our group met by the old lighthouse shortly after dawn. We took a path that follows the shoreline south to a quiet fishing village. Beyond the last cottages, a series of low stone walls marks the fields where sheep graze in summer. There was hardly any wind on the return trip, so the water looked almost flat until a small ferry crossed the bay. We stopped for tea near the harbor and bought fresh bread for tomorrow. My camera battery ran out before sunset but I did manage to get a picture of the boats coming home. I will share it when I get back next week.",
]
repeated = ["Copy " * 14, "Signal good. " * 16, "station report 12:30 " * 24, "abcd" * 256]
groups = dict(demo=demo, short=short, prose=longer, repeated=repeated)
names = ["deflate1", "deflate6", "deflate9", "brotli5", "brotli11", "zstd3", "zstd19"]
size, ptr, integer = c.c_size_t, c.c_void_p, c.c_int
enc = c.CDLL("libbrotlienc.so.1")
dec = c.CDLL("libbrotlidec.so.1")
zstd = c.CDLL("libzstd.so.1")
enc.BrotliEncoderCompress.argtypes = [integer, integer, integer, size, ptr, c.POINTER(size), ptr]
dec.BrotliDecoderDecompress.argtypes = [size, ptr, c.POINTER(size), ptr]
zstd.ZSTD_compress.argtypes = [ptr, size, ptr, size, integer]
zstd.ZSTD_compress.restype = size
zstd.ZSTD_decompress.argtypes = [ptr, size, ptr, size]
zstd.ZSTD_decompress.restype = size
zstd.ZSTD_versionString.restype = c.c_char_p


def codecs(raw):
    assert 0 < len(raw) <= 8192
    lengths = list(map(int, subprocess.check_output([helper], input=raw).split()))
    block = c.create_string_buffer(16384)
    out = c.create_string_buffer(len(raw) + 1)
    for quality in (5, 11):
        n = size(len(block))
        assert enc.BrotliEncoderCompress(quality, 16, 0, len(raw), raw, c.byref(n), block)
        m = size(len(out))
        assert dec.BrotliDecoderDecompress(n, block, c.byref(m), out) == 1
        assert m.value == len(raw) and out.raw[:m.value] == raw
        lengths.append(n.value)
    for level in (3, 19):
        n = zstd.ZSTD_compress(block, len(block), raw, len(raw), level)
        assert 0 < n <= len(block)
        m = zstd.ZSTD_decompress(out, len(out), block, n)
        assert m == len(raw) and out.raw[:m] == raw
        lengths.append(n)
    assert len(lengths) == len(names)
    return lengths


def framed(n):
    length = 21 + n
    return len(str(length)) + 1 + length


def report(group, samples, chat):
    lengths = [0] * (len(names) + 1)
    hits = [0] * len(names)
    measure = framed if chat else (lambda n: n)
    for index, sample in enumerate(samples):
        if chat:
            assert 0 < len(sample) <= 1024
        rows = codecs(sample)
        detail.writerow([group, index + 1, len(sample), *rows])
        lengths[0] += measure(len(sample))
        for i, n in enumerate(rows):
            use = n < len(sample) and (not chat or len(sample) > 4)
            lengths[i+1] += measure(n if use else len(sample))
            hits[i] += int(use)
    print(group, len(samples), *lengths, "compressed records", *hits)
    return lengths


if __name__ == "__main__":
    b = enc.BrotliEncoderVersion()
    print(platform.machine(), "Python", platform.python_version(),
          "Brotli", f"{b>>24}.{(b>>12)&4095}.{b&4095}",
          "Zstandard", zstd.ZSTD_versionString().decode())
    print("group count raw", *names)
    all_chat = []
    with pathlib.Path("lengths.csv").open("x", newline="") as f:
        detail = csv.writer(f, lineterminator="\n")
        detail.writerow(["group", "index", "bytes", *names])
        for name, group in groups.items():
            all_chat.append(report(name, [s.encode() for s in group], True))
        print("total", sum(map(len, groups.values())), *[sum(col) for col in zip(*all_chat)])
        print("Signature samples only, no chat framing")
        sigs = [subprocess.check_output([helper, "sign"], input=demo[i % 2].encode()) for i in range(8)]
        assert len(set(sigs)) == 8 and all(len(sig) == 3309 for sig in sigs)
        report("ML-DSA-65", sigs, False)
        report("Base64-signature", [base64.b64encode(sig) for sig in sigs], False)
