"""Fixed-size signed BW500 transfers. No station access or secret keys."""

import array
import hashlib
import io
import re
import subprocess
import wave
from dataclasses import dataclass

CONTROL = 153
SAMPLES = 258048
SIGNATURE_BYTES = 3309
PREFIX = b"\x00\x0a"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check_record(record, expected):
    if (len(record) != 12 + SIGNATURE_BYTES or record[:2] != PREFIX
            or not re.fullmatch(rb"[ -~]{10}", record[2:12]) or digest(record) != expected):
        raise ValueError("invalid signed record or digest")


def xor(blocks):
    value = 0
    for block in blocks:
        value ^= int.from_bytes(block, "big")
    return value.to_bytes(len(blocks[0]), "big")


@dataclass(frozen=True)
class Layout:
    level: int
    width: int
    size: int
    stripes: int
    samples: int

    @property
    def count(self):
        return (self.size + self.width - 1) // self.width

    @property
    def total(self):
        return self.count + self.stripes

    def members(self, stripe):
        return range(stripe, self.count, self.stripes)

    def packets(self, body):
        if len(body) != self.size:
            raise ValueError("wrong body length")
        chunks = [body[i:i+self.width].ljust(self.width, b"\0")
                  for i in range(0, self.size, self.width)]
        for stripe in range(self.stripes):
            chunks.append(xor([chunks[i] for i in self.members(stripe)]))
        tag = hashlib.sha256(body).digest()[:2]
        return [tag + i.to_bytes(2, "big") + block for i, block in enumerate(chunks)]

    def packet(self, record, expected, index):
        check_record(record, expected)
        if type(index) is not int or not 0 <= index < self.total:
            raise ValueError("invalid fragment index")
        return self.packets(record if self.level == 3 else record[2:12])[index]

    def recover(self, frames, tag):
        """Return (possibly absent body, diagnostics). Caller must verify the signed record."""
        if len(tag) != 2:
            raise ValueError("wrong tag length")
        blocks = {}
        duplicates = 0
        for frame in frames:
            if frame["level"] != self.level or frame["control"] != CONTROL:
                continue
            raw = bytes.fromhex(frame["payload_hex"])
            if raw[:2] != tag:
                continue
            i = int.from_bytes(raw[2:4], "big")
            if len(raw) != self.width + 4 or i >= self.total:
                raise ValueError("malformed fragment")
            if i in blocks:
                if blocks[i] != raw[4:]:
                    raise ValueError("conflicting fragment")
                duplicates += 1
            blocks[i] = raw[4:]
        info = dict(received=sorted(blocks), duplicates=duplicates, repaired=[], request=[])
        for stripe in range(self.stripes):
            parity = self.count + stripe
            indices = self.members(stripe)
            lost = [i for i in indices if i not in blocks]
            if parity not in blocks:
                info["request"].extend(lost)
                continue
            difference = xor([blocks[parity]] + [blocks[i] for i in indices if i in blocks])
            if len(lost) == 1:
                blocks[lost[0]] = difference
                info["repaired"].append(lost[0])
            elif lost:
                # Retransmit all but one, then reconstruct the last from parity.
                info["request"].extend(lost[:-1])
            elif any(difference):
                raise ValueError("inconsistent repair packet")
        if info["request"]:
            return None, info
        padded = b"".join(blocks[i] for i in range(self.count))
        if any(padded[self.size:]) or hashlib.sha256(padded[:self.size]).digest()[:2] != tag:
            raise ValueError("bad padding or tag")
        return padded[:self.size], info


LAYOUTS = {
    "full": Layout(3, 30, 12 + SIGNATURE_BYTES, 12, 235520),
    "detached": Layout(1, 5, 10, 1, SAMPLES),
}


def reference(modem, layout, packet):
    raw = subprocess.run(
        [str(modem), "encode-frame", str(layout.level), str(CONTROL), "-", "-", "pcm-f32le"],
        input=packet, stdout=subprocess.PIPE, check=True, env={}, timeout=30
    ).stdout
    if len(raw) != layout.samples * 4:
        raise ValueError("unexpected frame duration")
    pcm = array.array("h", (round(x * 32767) for x in array.array("f", raw)))
    data = io.BytesIO()
    with wave.open(data, "wb") as writer:
        writer.setparams((1, 2, 48000, 0, "NONE", ""))
        writer.writeframes(pcm.tobytes() + bytes(2 * (SAMPLES - layout.samples)))
    return data.getvalue()
