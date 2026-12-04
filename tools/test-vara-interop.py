#!/usr/bin/env python3
"""Drive a radio-free VARA interoperability fixture over guest audio bridges."""

import argparse
import array
from collections import deque
from contextlib import ExitStack
import hashlib
import json
import math
from pathlib import Path
import queue
import random
import re
import socket
import struct
import subprocess
import threading
import time
import wave


SAMPLE_RATE = 48_000
# Narrow level 13 carries two FEC blocks in 7.512 seconds, plus capture margins.
MAX_RECORD = 8 * SAMPLE_RATE
PCM_WINDOW = SAMPLE_RATE // 100
PCM_TICK = SAMPLE_RATE // 50
DEFAULT_CALLSIGNS = ("KN6MQS", "W1A")
BASE_PORTS = (28760, 28770)
HF_PROFILES = {32: (1, 0.5, -9, 17), 22: (2, 1, -4, 18)}
RETURN_PAYLOAD = b"F> 79\r"


class BenchFault(Exception):
    """The bench could not establish or maintain the test transport."""


class SpeedLimitedPeer(Exception):
    """A decoded stock setup explicitly advertised its speed-limited capability."""


class FixtureFailure(Exception):
    """The fixture did not meet its acceptance criteria."""


def read_exact(stream, size):
    data = bytearray()
    while len(data) < size:
        chunk = stream.recv(size - len(data))
        if not chunk:
            raise EOFError
        data.extend(chunk)
    return bytes(data)


def read_pcm(stream):
    count, = struct.unpack(">I", read_exact(stream, 4))
    if not 1 <= count <= MAX_RECORD:
        raise BenchFault(f"invalid audio record length {count}")
    return read_exact(stream, count * 4)


def write_pcm(stream, pcm):
    stream.sendall(struct.pack(">I", len(pcm) // 4) + pcm)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_replacement(path):
    with wave.open(str(path), "rb") as source:
        channels = source.getnchannels()
        if channels not in (1, 2) or source.getsampwidth() != 2 or source.getframerate() != SAMPLE_RATE:
            raise ValueError("replacement must be a mono or stereo 48 kHz PCM16 WAV")
        samples = array.array("h", source.readframes(source.getnframes()))
    return array.array("f", (sample / 32768 for sample in samples[::channels])).tobytes()


def stop(process):
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


class Trial:
    def __init__(self, args, transcript):
        self.args = args
        self.transcript = transcript
        self.start = time.monotonic()
        self.changed = threading.Condition()
        self.log_lock = threading.Lock()
        self.commands = [bytearray(), bytearray()]
        self.received = [bytearray(), bytearray()]
        self.closed = set()
        self.transport_fault = None
        self.disconnected = [False, False]
        self.measurements = {}
        self.fault_injected = False
        self.stock_retry_seen = False
        self.rate_reply_injected = False
        self.initial_offer_sha = None
        self.reconnect_offers = 0
        self.phase = "bridge setup"
        self.tearing_down = False
        self.hf_workers = {}
        self.expected_streams = None
        self.awgn_rng = {
            "stock": random.Random(args.stock_awgn_seed),
            "linkwise": random.Random(args.stock_awgn_seed + 1),
        }
        self.awgn_records = {"stock": 0, "linkwise": 0}

    def log(self, *items):
        with self.log_lock:
            line = f"{time.monotonic() - self.start:8.3f} " + " ".join(map(str, items))
            print(line, flush=True)
            print(line, file=self.transcript, flush=True)

    def start_linkwise(self, stack, role):
        mode = (
            ["--serve-virtual-bw500", self.args.callsigns[role], str(self.args.profile)]
            if self.args.bandwidth == 500
            else ["--serve-virtual-wide", self.args.callsigns[role], str(self.args.bandwidth)]
        )
        if self.args.bw500_rx_through_7:
            mode.extend(["--rx-through-7", str(self.args.bw500_rx_through_7)])
        if self.args.through_level:
            mode.extend(["--through-level", str(self.args.through_level), str(self.args.tone_profile)])
        stderr = stack.enter_context((self.args.output / f"linkwise-{role}.stderr").open("w"))
        process = subprocess.Popen(
            [str(self.args.modem), *mode, "0", "0", "0"],
            stdout=subprocess.PIPE, stderr=stderr, text=True,
        )
        stack.callback(process.stdout.close)
        stack.callback(stop, process)
        startup = process.stdout.readline()
        ports = re.findall(r"127\.0\.0\.1:(\d+)", startup)
        if len(ports) != 3:
            raise BenchFault(f"Linkwise did not expose its three sockets: {startup!r}")
        return [
            stack.enter_context(socket.create_connection(("127.0.0.1", int(port))))
            for port in ports
        ]

    def record_stream(self, source, role):
        name = ("caller", "responder")[role]
        with (self.args.output / f"{name}-stream.f32").open("wb") as audio, (
            self.args.output / f"{name}-chunks.tsv"
        ).open("w") as timing:
            while True:
                pcm = read_pcm(source)
                audio.write(pcm)
                print(f"{time.monotonic() - self.start:.6f}\t{len(pcm) // 4}", file=timing)
                yield pcm

    def save_burst(self, role, index, pcm):
        name = ("caller", "responder")[role]
        (self.args.output / f"{name}-{index:02}.f32").write_bytes(pcm)
        self.log(name, "burst", index, len(pcm) // 4)

    def impair(self, pcm, role):
        source = "stock" if role == (self.args.case == "linkwise-caller") else "linkwise"
        snr = self.args.stock_awgn_db if source == "stock" else self.args.linkwise_awgn_db
        if snr is not None:
            audio = array.array("f", pcm)
            active = [
                sample
                for start in range(0, len(audio), PCM_WINDOW)
                if (window := audio[start:start + PCM_WINDOW])
                and sum(sample * sample for sample in window) >= 0.0001 * len(window)
                for sample in window
            ]
            if active:
                rms = math.sqrt(sum(sample * sample for sample in active) / len(active))
                sigma = rms * math.sqrt(SAMPLE_RATE / 6000) * 10 ** (-snr / 20)
                gain = self.args.stock_awgn_gain
                rng = self.awgn_rng[source]
                noisy = array.array("f", (gain * (sample + rng.gauss(0, sigma)) for sample in audio))
                if any(abs(sample) > 1.0 for sample in noisy):
                    raise BenchFault("AWGN exceeds the PCM range; reduce --stock-awgn-gain")
                pcm = noisy.tobytes()
                index = self.awgn_records[source]
                (self.args.output / f"{source}-awgn-{index:02}.f32").write_bytes(pcm)
                self.awgn_records[source] += 1
                self.log(f"{source} AWGN", role, len(audio),
                         f"signal_rms={gain * rms:.5f}", f"noise_sigma={gain * sigma:.5f}")
        if role not in self.hf_workers:
            return pcm
        process = self.hf_workers[role]
        header = struct.pack(">I", len(pcm) // 4)
        process.stdin.write(header + pcm)
        process.stdin.flush()
        if process.stdout.read(4) != header:
            raise BenchFault("GNU Radio returned an invalid PCM header")
        result = process.stdout.read(len(pcm))
        if len(result) != len(pcm):
            raise BenchFault("GNU Radio returned a truncated PCM record")
        return result

    def stock_bursts(self, source, role):
        history = deque(maxlen=5)
        active = []
        quiet = 0
        buffered = bytearray()
        index = 0
        for pcm in self.record_stream(source, role):
            buffered.extend(pcm)
            while len(buffered) >= PCM_WINDOW * 4:
                window = bytes(buffered[:PCM_WINDOW * 4])
                del buffered[:PCM_WINDOW * 4]
                samples = array.array("f", window)
                loud = sum(sample * sample for sample in samples) >= PCM_WINDOW * 0.0001
                if loud and not active:
                    active.extend(history)
                if active:
                    active.append(window)
                    quiet = 0 if loud else quiet + 1
                    if quiet >= 10 or len(active) >= MAX_RECORD // PCM_WINDOW:
                        burst = b"".join(active)
                        self.save_burst(role, index, burst)
                        yield index, burst
                        index += 1
                        active.clear()
                        quiet = 0
                history.append(window)

    def stock_to_linkwise(self, source, target, role):
        for index, burst in self.stock_bursts(source, role):
            if not self.drop_stock_ack(role, index, burst):
                pcm = self.stock_data_fault(role, index, burst)
                write_pcm(target, self.impair(pcm, role))

    def stock_data_fault(self, role, index, burst):
        if role != 0 or self.phase != "first delivery":
            return burst
        frames = len(burst) // 4
        if self.fault_injected:
            if self.args.raise_stock_rate and 4.8 * SAMPLE_RATE <= frames <= 5.4 * SAMPLE_RATE:
                self.stock_retry_seen = True
            return burst
        if self.received[1] or not 4 * SAMPLE_RATE <= frames <= 5 * SAMPLE_RATE:
            return burst
        if self.args.corrupt_stock_first:
            label = "stock first DATA"
        elif self.args.corrupt_stock_after_prefix and b"BUFFER 157\r" in self.commands[0]:
            label = "stock DATA after acknowledged prefix"
        else:
            return burst
        self.save_fault(self.args.replacement, index, label)
        return self.args.replacement

    def drop_stock_ack(self, role, index, burst):
        if (
            not self.args.drop_stock_ack or self.fault_injected or role != 1
            or self.phase != "first delivery"
        ):
            return False
        delivered = len(self.received[1])
        frames = len(burst) // 4
        if self.args.drop_stock_ack == "intermediate":
            match = delivered == 43 and 20_000 <= frames <= 27_000
        else:
            match = delivered == self.args.payload_length and 27_000 <= frames <= 35_000
        if match:
            (self.args.output / "dropped.f32").write_bytes(burst)
            self.fault_injected = True
            self.log("FAULT withheld stock", self.args.drop_stock_ack, "acknowledgment", index)
        return match

    def play_to_stock(self, source, target, role, stock_source=False):
        frames = queue.Queue()

        def receive():
            if stock_source:
                for _, pcm in self.stock_bursts(source, role):
                    frames.put(self.impair(pcm, role))
                return
            for index, pcm in enumerate(self.record_stream(source, role)):
                self.save_burst(role, index, pcm)
                if self.drop_reconnect_offer(role, index, pcm) or self.drop_linkwise_ack(role, index, pcm):
                    continue
                if self.args.expected_sha and not self.fault_injected and sha256(pcm) == self.args.expected_sha:
                    pcm = self.args.replacement
                    self.save_fault(pcm, index, "guarded Linkwise burst")
                if (
                    self.args.raise_stock_rate and self.stock_retry_seen
                    and not self.rate_reply_injected and sha256(pcm) == self.args.rate_ack_sha
                ):
                    pcm = self.args.rate_reply
                    (self.args.output / "injected-rate-reply.f32").write_bytes(pcm)
                    self.rate_reply_injected = True
                    self.log("FAULT substituted captured rate-increase acknowledgment", index)
                frames.put(self.impair(pcm, role))

        self.worker(receive)
        tick = time.monotonic()
        pending = bytearray()
        silence = bytes(PCM_TICK * 4)
        name = ("caller", "responder")[role]
        with (self.args.output / f"{name}-playback.f32").open("wb") as audio, (
            self.args.output / f"{name}-playback.tsv"
        ).open("w") as timing:
            while True:
                time.sleep(max(0, tick - time.monotonic()))
                tick += PCM_TICK / SAMPLE_RATE
                if not pending:
                    try:
                        pending.extend(frames.get_nowait())
                    except queue.Empty:
                        pass
                chunk = bytes(pending[:len(silence)]).ljust(len(silence), b"\x00")
                del pending[:len(silence)]
                write_pcm(target, chunk)
                audio.write(chunk)
                print(f"{time.monotonic() - self.start:.6f}\t{PCM_TICK}", file=timing)

    def drop_reconnect_offer(self, role, index, pcm):
        # Use the called-station-keyed PCM from the successful first contact.
        if not self.args.drop_reconnect_offer or role != 1 or len(pcm) != 47136 * 4:
            return False
        digest = sha256(pcm)
        if self.phase == "connect" and self.initial_offer_sha is None:
            self.initial_offer_sha = digest
        if self.phase != "reconnect" or digest != self.initial_offer_sha:
            return False
        self.reconnect_offers += 1
        self.measurements["reconnect_offers"] = self.reconnect_offers
        if self.reconnect_offers > 1:
            self.log("relayed repeated connect offer", index, digest)
            return False
        (self.args.output / "dropped.f32").write_bytes(pcm)
        self.fault_injected = True
        self.log("FAULT withheld first reconnect offer", index, digest)
        return True

    def drop_linkwise_ack(self, role, index, pcm):
        kind = self.args.drop_linkwise_ack
        if not kind or self.fault_injected or role != 1 or self.phase != "first delivery":
            return False
        if kind == "intermediate":
            match = len(pcm) == 16416 * 4
        else:
            buffers = re.findall(rb"BUFFER (\d+)\r", self.commands[0])
            match = len(pcm) == 22560 * 4 and buffers and 0 < int(buffers[-1]) <= 43
        if match:
            (self.args.output / "dropped.f32").write_bytes(pcm)
            self.fault_injected = True
            self.log("FAULT withheld Linkwise", kind, "acknowledgment", index)
        return match

    def save_fault(self, pcm, index, label):
        (self.args.output / "injected.f32").write_bytes(pcm)
        self.fault_injected = True
        self.log("FAULT replaced", label, index)

    def relay_stock(self, source, target, role):
        for pcm in self.record_stream(source, role):
            # Only the two-block BW500 L13 over is 313 OFDM symbols long.
            if (self.args.corrupt_double_once == ("caller", "responder")[role]
                    and not self.fault_injected and len(pcm) == 313 * 1152 * 4):
                # Keep the reference, the entire first block and the beginning
                # of the second intact. Zero only the rest of the second block.
                start = 175 * 1152 * 4
                pcm = pcm[:start] + bytes(len(pcm) - start)
                self.save_fault(pcm, role, "second FEC block in level-13 over")
            if self.args.pace_virtual:
                time.sleep(len(pcm) / (4 * SAMPLE_RATE))
            write_pcm(target, self.impair(pcm, role))

    def worker(self, target, *args):
        def run():
            try:
                target(*args)
            except (BenchFault, EOFError, OSError) as error:
                with self.changed:
                    if self.tearing_down or self.transport_fault is not None:
                        return
                    detail = str(error) or type(error).__name__
                    self.transport_fault = BenchFault(f"audio transport: {detail}")
                    self.closed.add("audio")
                    self.changed.notify_all()
                self.log("AUDIO FAULT", self.transport_fault)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return thread

    def receive_host(self, stream, role, command):
        channel = "command" if command else "data"
        try:
            while chunk := stream.recv(4096):
                with self.changed:
                    destination = self.commands if command else self.received
                    destination[role].extend(chunk)
                    self.log(role, channel, repr(chunk) if command else len(chunk))
                    self.changed.notify_all()
        finally:
            with self.changed:
                self.closed.add((role, channel))
                self.changed.notify_all()

    def wait_for(self, condition, seconds):
        with self.changed:
            self.changed.wait_for(lambda: condition() or self.closed, timeout=seconds)
            if self.transport_fault is not None:
                raise self.transport_fault
            if not condition():
                raise FixtureFailure(f"{self.phase}: timeout or closed channel {sorted(self.closed, key=str)}")

    def command(self, stream, text):
        self.log("send command", text)
        stream.sendall(text.encode("ascii") + b"\r")

    def run(self):
        stock_roles = {
            "stock": (0, 1), "linkwise-caller": (1,), "linkwise-responder": (0,),
            "linkwise": (),
        }[self.args.case]
        with ExitStack() as stack:
            if self.args.hf_snr:
                delay, spread, echo, seed = HF_PROFILES[self.args.hf_snr]
                for role in range(2):
                    stderr = stack.enter_context((self.args.output / f"gnuradio-{role}.stderr").open("w"))
                    process = subprocess.Popen(
                        ["docker", "run", "--rm", "-i", "-e", "BENCH_RICIAN_K=10",
                         "-v", f"{self.args.hf_worker.resolve()}:/bench-channel.py:ro",
                         "linkwise-hf-bench", "python3", "-u", "/bench-channel.py",
                         str(self.args.hf_snr), str(delay), str(spread), str(echo), str(seed)],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
                    )
                    stack.callback(process.stdout.close)
                    stack.callback(process.stdin.close)
                    stack.callback(stop, process)
                    self.hf_workers[role] = process
            channels = [None, None]
            listeners = {}
            for role in stock_roles:
                listeners[role] = []
                base = self.args.stock_bridge_base or BASE_PORTS[role]
                for port in range(base, base + 3):
                    listener = stack.enter_context(socket.create_server(("127.0.0.1", port)))
                    listener.settimeout(45)
                    listeners[role].append(listener)
            self.log(
                "listeners ready",
                ", ".join(str(self.args.stock_bridge_base or BASE_PORTS[role]) for role in stock_roles),
            )
            for role in stock_roles:
                channels[role] = [stack.enter_context(listener.accept()[0]) for listener in listeners[role]]
            for role in {0, 1} - set(stock_roles):
                channels[role] = self.start_linkwise(stack, role)
            for role in stock_roles:
                channels[role][2].sendall(b"\x01")

            workers = []
            for role, (command, data, audio) in enumerate(channels):
                target = channels[1 - role][2]
                if len(stock_roles) == 2 and self.args.hf_snr:
                    workers.append(self.worker(self.play_to_stock, audio, target, role, True))
                elif len(stock_roles) in (0, 2):
                    workers.append(self.worker(self.relay_stock, audio, target, role))
                elif role in stock_roles:
                    workers.append(self.worker(self.stock_to_linkwise, audio, target, role))
                else:
                    workers.append(self.worker(self.play_to_stock, audio, target, role))
                workers.append(self.worker(self.receive_host, command, role, True))
                workers.append(self.worker(self.receive_host, data, role, False))
            try:
                self.exchange(channels)
                with self.changed:
                    if self.transport_fault is not None:
                        raise self.transport_fault
                    self.tearing_down = True
            finally:
                with self.changed:
                    self.tearing_down = True
                for sockets in channels:
                    for stream in sockets:
                        try:
                            stream.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass
                for worker in workers:
                    worker.join(timeout=2)

    def responder_data_levels(self):
        stderr = self.args.output / "linkwise-1.stderr"
        if not stderr.exists():
            return []
        return [int(level) for level in re.findall(
            r"^BW500 virtual responder accepted DATA level (\d+)$", stderr.read_text(), re.MULTILINE
        )]

    def rate_evidence(self):
        evidence = []
        for role, name in enumerate(("caller", "responder")):
            stderr = self.args.output / f"linkwise-{role}.stderr"
            if stderr.exists():
                log = stderr.read_text()
                def levels(action):
                    pattern = rf"^BW{self.args.bandwidth} virtual {name} {action} DATA level (\d+)$"
                    return list(map(int, re.findall(pattern, log, re.MULTILINE)))
                evidence.append({"source": "linkwise", "tx": levels("sent"), "rx": levels("accepted")})
            else:
                reports = re.findall(rb"(?:^|\r)BITRATE \((\d+)\) +[0-9.]+ bps (TX|RX)(?=\r)",
                                     bytes(self.commands[role]))
                evidence.append({"source": "stock", **{
                    key: [int(level) for level, mode in reports if mode == key.upper().encode()]
                    for key in ("tx", "rx")
                }})
        return evidence

    def exchange_payloads(self):
        if self.args.stock_binary_seed is None:
            first = bytes(index % 256 for index in range(self.args.payload_length))
            reply = RETURN_PAYLOAD if self.args.reply_length is None else bytes(index % 256 for index in reversed(range(self.args.reply_length)))
            return 0, first, reply, first[::-1]
        sender = int(self.args.case == "linkwise-caller")
        rng = random.Random(self.args.stock_binary_seed)

        def binary(length):
            return b"\x00\xff" + rng.randbytes(length - 2)

        return sender, binary(self.args.payload_length), binary(self.args.reply_length), binary(self.args.payload_length)

    def exchange(self, channels):
        self.phase = "setup"
        for (command, _, _), callsign in zip(channels, self.args.callsigns):
            self.command(command, "ABORT")
            time.sleep(2)
            for text in (
                f"MYCALL {callsign}", f"BW{self.args.bandwidth}", "P2P SESSION",
                "COMPRESSION OFF", "CWID OFF", "VERSION",
            ):
                self.command(command, text)
        caller_command, caller_data, _ = channels[0]
        peer_command, _, _ = channels[1]
        self.command(peer_command, "LISTEN ON")
        time.sleep(2)
        self.phase = "connect"
        connect_started = time.monotonic()
        pair = " ".join(self.args.callsigns)
        self.command(caller_command, f"CONNECT {pair}")
        connected = f"CONNECTED {pair} {self.args.bandwidth}\r".encode("ascii")
        self.wait_for(lambda: all(connected in messages for messages in self.commands), 35)
        self.measurements["connect_seconds"] = time.monotonic() - connect_started
        if self.args.case == "linkwise-responder" and (self.args.through_level or self.args.bw500_rx_through_7):
            log = (self.args.output / "linkwise-1.stderr").read_text()
            capability = re.search(r"^BW\d+ virtual responder decoded caller setup high_speed=(true|false)$",
                                   log, re.MULTILINE)
            if capability:
                self.measurements["stock_caller_high_speed"] = capability[1] == "true"
                if capability[1] == "false":
                    self.command(caller_command, "ABORT")
                    raise SpeedLimitedPeer("stock caller advertised high_speed=false in its decoded setup")
        sender, first, reply, second = self.exchange_payloads()
        recipient = 1 - sender
        _, send_data, _ = channels[sender]
        _, reply_data, _ = channels[recipient]
        deliveries = (
            ("first delivery", send_data, first, recipient, first),
            ("reverse delivery", reply_data, reply, sender, reply),
            ("second delivery", send_data, second, recipient, first + second),
        )
        expected_streams = [b"", b""]
        expected_streams[sender] = reply
        expected_streams[recipient] = first + second
        late_delay = self.args.late_caller_write_delay
        if late_delay is not None:
            deliveries = (
                deliveries[0],
                ("late caller write", caller_data, b"\x01\x00", 1, first + b"\x01\x00"),
            )
            expected_streams = [b"", first + b"\x01\x00"]
        self.expected_streams = expected_streams
        if self.args.stock_binary_seed is not None:
            (self.args.output / "host-oracle.json").write_text(json.dumps({
                "sender_role": sender,
                "writes": [{"recipient": role, "bytes_hex": payload.hex()}
                           for _, _, payload, role, _ in deliveries],
                "reconnect_recipient": recipient,
                "reconnect_bytes_hex": b"fresh link\x00\xff".hex(),
            }, indent=2) + "\n")
        transfer_started = time.monotonic()
        for phase, stream, payload, role, expected in deliveries:
            self.phase = phase
            self.log(phase, "queue", len(payload))
            caller_offset = len(self.commands[0])
            responder_offset = len(self.commands[1])
            delivery_started = time.monotonic()
            stream.sendall(payload)
            self.wait_for(lambda: len(self.received[role]) >= len(expected),
                          240 if self.args.through_level else 85)
            if self.received[role] != expected:
                raise FixtureFailure(f"{phase}: payload mismatch")
            self.measurements[phase + "_seconds"] = time.monotonic() - delivery_started
            self.log(phase, "exact", len(payload))
            if phase == "first delivery" and (self.args.drop_stock_ack or self.args.drop_linkwise_ack == "final"):
                self.wait_for(lambda: b"BUFFER 0\r" in self.commands[0][caller_offset:], 35)
            if phase == "first delivery" and late_delay is not None:
                if late_delay >= 0:
                    self.wait_for(lambda: b"BUFFER 0\r" in self.commands[0][caller_offset:], 15)
                    time.sleep(late_delay)
                elif b"BUFFER 0\r" in self.commands[0][caller_offset:]:
                    raise BenchFault("the caller queue drained before the late write")
            if phase == deliveries[-1][0] and self.args.verify_disconnect:
                sender_offset = caller_offset if sender == 0 else responder_offset
                self.wait_for(lambda: b"BUFFER 0\r" in self.commands[sender][sender_offset:], 15)
        if (self.args.replacement or self.args.drop_stock_ack or self.args.drop_linkwise_ack) and not self.fault_injected:
            raise BenchFault("guarded fault stimulus was never sent")
        if self.args.raise_stock_rate and not self.rate_reply_injected:
            raise BenchFault("guarded rate acknowledgment was never sent")
        self.measurements["transfer_seconds"] = time.monotonic() - transfer_started
        self.phase = "disconnect"
        disconnect_started = time.monotonic()
        command_offsets = [len(messages) for messages in self.commands]
        closing_command = peer_command if self.args.disconnect_from == "responder" else caller_command
        self.command(closing_command, "DISCONNECT")
        def observed_disconnect():
            self.disconnected = [
                b"DISCONNECTED\r" in messages[offset:]
                for messages, offset in zip(self.commands, command_offsets)
            ]
            return all(self.disconnected)

        if self.args.verify_disconnect:
            self.wait_for(observed_disconnect, 15)
            self.measurements["disconnect_seconds"] = time.monotonic() - disconnect_started
        else:
            time.sleep(3)
            observed_disconnect()
        if self.received != expected_streams:
            raise FixtureFailure("duplicate or unexpected host DATA")
        if self.args.verify_reconnect:
            self.phase = "reconnect"
            command_offsets = [len(messages) for messages in self.commands]
            self.command(caller_command, f"CONNECT {pair}")
            self.wait_for(
                lambda: all(
                    connected in messages[offset:]
                    for messages, offset in zip(self.commands, command_offsets)
                ),
                35,
            )
            probe = b"fresh link\x00\xff"
            self.expected_streams = expected_streams.copy()
            self.expected_streams[recipient] += probe
            send_data.sendall(probe)
            self.wait_for(lambda: len(self.received[recipient]) >= len(self.expected_streams[recipient]), 30)
            if self.received != self.expected_streams:
                raise FixtureFailure("reconnect: duplicate or unexpected host DATA")
            self.wait_for(lambda: b"BUFFER 0\r" in self.commands[sender][command_offsets[sender]:], 15)
            command_offsets = [len(messages) for messages in self.commands]
            self.command(closing_command, "DISCONNECT")
            self.wait_for(observed_disconnect, 15)
            if self.args.drop_reconnect_offer and self.reconnect_offers < 2:
                raise BenchFault("missing withheld and repeated keyed connect offers")
            self.log("reconnect exact", len(probe))
        sizes = " + ".join(str(len(delivery[2])) for delivery in deliveries)
        self.log("HOST DATA" if (self.args.bw500_rx_through_7 or self.args.through_level) else "PASS", f"{sizes} exact bytes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=("stock", "linkwise", "linkwise-caller", "linkwise-responder"))
    parser.add_argument("output", type=Path, help="new directory for the transcript and PCM")
    parser.add_argument("--callsigns", nargs=2, metavar=("CALLER", "RESPONDER"),
                        type=str.upper, default=DEFAULT_CALLSIGNS,
                        help="station callsigns for this run, including a registered stock station")
    parser.add_argument("--modem", type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--bw500-rx-through-7", metavar="TONE_PROFILE", type=Path,
                        help="require stock caller DATA at levels 5, 6 and 7 on the BW500 Linkwise responder")
    parser.add_argument("--through-level", type=int, metavar="MAX",
                        help="require both stations to transmit and receive DATA at this level")
    parser.add_argument("--tone-profile", type=Path, help="measured tone filters for --through-level")
    parser.add_argument("--corrupt-double-once", choices=("caller", "responder"),
                        help="damage the second block of one BW500 level-13 virtual burst")
    parser.add_argument("--bandwidth", type=int, default=500, choices=(500, 2300, 2750))
    parser.add_argument("--payload-length", type=int)
    parser.add_argument("--reply-length", type=int, help="send a binary reply of this length")
    parser.add_argument("--stock-binary-seed", type=int,
                        help="send seeded binary DATA from stock in either mixed BW500 role")
    parser.add_argument("--stock-bridge-base", type=int, help="override the bridge base port for a mixed run")
    parser.add_argument("--verify-disconnect", action="store_true", help="require both endpoints to report disconnect after DATA drains")
    parser.add_argument("--disconnect-from", choices=("caller", "responder"), default="caller")
    parser.add_argument("--verify-reconnect", action="store_true", help="require a fresh exact transfer on the same host sockets")
    parser.add_argument("--late-caller-write-delay", type=float, help="send a two-byte caller continuation after BUFFER 0, or before the final ACK with -1")
    impairment = parser.add_mutually_exclusive_group()
    impairment.add_argument("--stock-awgn-db", type=float,
                            help="add AWGN to each stock-to-Linkwise PCM record, referenced to 3 kHz")
    parser.add_argument("--linkwise-awgn-db", type=float,
                        help="add AWGN to Linkwise-to-stock playback bursts, referenced to 3 kHz")
    parser.add_argument("--stock-awgn-seed", type=int, default=1)
    parser.add_argument("--stock-awgn-gain", type=float, default=1.0,
                        help="scale each impaired signal and its noise together before float PCM ingress")
    impairment.add_argument("--replace-burst", nargs=2, type=Path, metavar=("ORIGINAL_F32", "REPLACEMENT_WAV"))
    impairment.add_argument("--corrupt-stock-first", type=Path, metavar="REPLACEMENT_WAV")
    impairment.add_argument("--corrupt-stock-after-prefix", type=Path, metavar="REPLACEMENT_WAV")
    impairment.add_argument("--drop-stock-ack", choices=("intermediate", "final"))
    impairment.add_argument("--drop-reconnect-offer", action="store_true", help="withhold the first native BW500 connect offer on a stock caller reconnect")
    impairment.add_argument("--drop-linkwise-ack", choices=("intermediate", "final"))
    parser.add_argument("--raise-stock-rate", nargs=2, type=Path, metavar=("ACK_F32", "INCREASE_F32"))
    parser.add_argument("--pace-virtual", action="store_true",
                        help="wait each burst's audio duration in the two-Linkwise case")
    parser.add_argument("--hf-snr", type=int, choices=HF_PROFILES)
    parser.add_argument("--hf-worker", type=Path, help="GNU Radio framed-PCM worker script")
    args = parser.parse_args()
    if (args.callsigns[0] == args.callsigns[1] or
            any(not re.fullmatch(r"[A-Z0-9]{1,6}(?:-(?:[1-9]|1[0-5]))?", call) for call in args.callsigns)):
        parser.error("--callsigns requires distinct station callsigns with optional SSIDs 1–15")
    if args.corrupt_double_once and (args.case != "linkwise" or args.bandwidth != 500 or args.through_level != 13):
        parser.error("--corrupt-double-once needs two Linkwise BW500 endpoints and --through-level 13")
    if args.through_level is not None and (
        args.case == "stock" or args.bw500_rx_through_7 or not args.tone_profile
        or not args.tone_profile.is_file()
        or not 5 <= args.through_level <= (13 if args.bandwidth == 500 else 14)
    ):
        parser.error("--through-level needs a Linkwise endpoint, an in-band level above 4 and --tone-profile")
    if args.tone_profile and not args.through_level:
        parser.error("--tone-profile requires --through-level")
    if args.bw500_rx_through_7 and (
        args.case != "linkwise-responder" or args.bandwidth != 500
        or not args.profile or not args.profile.is_file() or not args.bw500_rx_through_7.is_file()
    ):
        parser.error("--bw500-rx-through-7 requires linkwise-responder at BW500 and existing base and tone profiles")
    awgn_levels = [snr for snr in (args.stock_awgn_db, args.linkwise_awgn_db) if snr is not None]
    if awgn_levels and (
        args.case not in ("linkwise-caller", "linkwise-responder")
        or args.bandwidth != 500 or args.hf_snr
        or any(not -30 <= snr <= 60 for snr in awgn_levels)
        or not 0 < args.stock_awgn_gain <= 1
    ):
        parser.error("AWGN requires a mixed BW500 run, -30 to 60 dB, gain in (0, 1], and no HF worker")
    if args.hf_snr and (args.bandwidth != 500 or not args.hf_worker or not args.hf_worker.is_file()):
        parser.error("--hf-snr requires BW500 and an existing --hf-worker script")
    if args.pace_virtual and args.case != "linkwise":
        parser.error("--pace-virtual requires the two-Linkwise case")
    if args.late_caller_write_delay is not None and (
        args.bandwidth != 500
        or not (args.late_caller_write_delay == -1 or 0 <= args.late_caller_write_delay <= 15)
    ):
        parser.error("late caller writes require BW500 and a delay of -1 or 0–15 seconds")
    if args.drop_reconnect_offer and (
        args.case != "linkwise-responder" or args.bandwidth != 500 or not args.verify_reconnect
    ):
        parser.error("--drop-reconnect-offer needs a stock BW500 caller and --verify-reconnect")
    if args.verify_reconnect:
        args.verify_disconnect = True
    max_payload = 16_384 if args.through_level else (512 if args.bw500_rx_through_7 else 256)
    if args.through_level:
        default_length = 4096 if args.bandwidth == 500 and not args.corrupt_double_once else 12_288
        if args.payload_length is None:
            args.payload_length = default_length
        if args.reply_length is None:
            args.reply_length = default_length
    if args.payload_length is None:
        args.payload_length = 512 if args.bw500_rx_through_7 else (203 if args.bandwidth == 500 else 13)
    if not 1 <= args.payload_length <= max_payload:
        parser.error(f"payload length must be between 1 and {max_payload} bytes")
    max_reply = max_payload if args.through_level else 256
    if args.reply_length is not None and not 1 <= args.reply_length <= max_reply:
        parser.error(f"reply length must be between 1 and {max_reply} bytes")
    if args.stock_binary_seed is not None and (
        args.case not in ("linkwise-caller", "linkwise-responder") or (args.bandwidth != 500 and not args.through_level)
        or args.payload_length < 2 or args.reply_length is None or args.reply_length < 2
        or not args.verify_reconnect or args.late_caller_write_delay is not None
        or args.replace_burst or args.corrupt_stock_first or args.corrupt_stock_after_prefix
        or args.drop_stock_ack or args.drop_linkwise_ack or args.raise_stock_rate
    ):
        parser.error("stock binary fixtures require a mixed BW500 or multi-rate run, two payloads of at least two bytes, reconnect, and no caller-specific faults")
    if args.stock_bridge_base is not None and (
        args.case in ("stock", "linkwise") or not 1024 <= args.stock_bridge_base <= 65533
    ):
        parser.error("--stock-bridge-base requires one stock endpoint and three valid ports")
    if args.case != "stock" and (args.modem is None or (args.bandwidth == 500 and args.profile is None)):
        parser.error("Linkwise runs require --modem and BW500 also requires --profile")
    if args.case == "stock" and args.replace_burst:
        parser.error("burst replacement requires a Linkwise endpoint")
    if args.corrupt_stock_first and (args.case != "linkwise-responder" or args.bandwidth != 500):
        parser.error("stock first-frame corruption requires the BW500 Linkwise-responder case")
    if args.corrupt_stock_after_prefix and (
        args.case != "linkwise-responder" or args.bandwidth != 500 or args.payload_length != 200
    ):
        parser.error("stock prefix corruption requires the 200-byte BW500 Linkwise-responder case")
    if args.drop_stock_ack and (args.case != "linkwise-caller" or args.bandwidth != 500 or args.payload_length != 200):
        parser.error("stock acknowledgment loss requires the 200-byte BW500 Linkwise-caller case")
    if args.drop_linkwise_ack and (args.case != "linkwise-responder" or args.bandwidth != 500 or args.payload_length != 200):
        parser.error("Linkwise acknowledgment loss requires the 200-byte BW500 Linkwise-responder case")
    if args.raise_stock_rate:
        if not args.corrupt_stock_first:
            parser.error("--raise-stock-rate requires --corrupt-stock-first")
        try:
            expected_ack, increase = args.raise_stock_rate
            args.rate_ack_sha = file_sha256(expected_ack)
            args.rate_reply = increase.read_bytes()
            if len(args.rate_reply) % 4 or not 0 < len(args.rate_reply) <= MAX_RECORD * 4:
                raise ValueError("rate reply must contain one valid f32 audio record")
        except (OSError, ValueError) as error:
            parser.error(str(error))
    args.replacement = None
    args.expected_sha = None
    if args.replace_burst or args.corrupt_stock_first or args.corrupt_stock_after_prefix:
        try:
            if args.replace_burst:
                original, replacement = args.replace_burst
                args.replacement = read_replacement(replacement)
                original_pcm = original.read_bytes()
                if len(args.replacement) != len(original_pcm):
                    raise ValueError("the replacement must have the same length as the guarded burst")
                args.expected_sha = sha256(original_pcm)
            else:
                args.replacement = read_replacement(args.corrupt_stock_first or args.corrupt_stock_after_prefix)
            if not 0 < len(args.replacement) <= MAX_RECORD * 4:
                raise ValueError("the replacement must contain one valid audio record")
        except (OSError, ValueError, wave.Error) as error:
            parser.error(str(error))

    args.output.mkdir(parents=True)
    manifest = {
        "case": args.case,
        "callsigns": args.callsigns,
        "hf_snr_db": args.hf_snr,
        "stock_awgn_db_3khz": args.stock_awgn_db,
        "linkwise_awgn_db_3khz": args.linkwise_awgn_db,
        "stock_awgn_gain": args.stock_awgn_gain if awgn_levels else None,
        "stock_awgn_seed": args.stock_awgn_seed if awgn_levels else None,
        "hf_delay_spread_echo_seed": HF_PROFILES.get(args.hf_snr),
        "hf_worker_sha256": file_sha256(args.hf_worker) if args.hf_worker else None,
        "pace_virtual": args.pace_virtual,
        "bandwidth": args.bandwidth,
        "through_level": args.through_level,
        "corrupt_double_once": args.corrupt_double_once,
        "tone_profile_sha256": file_sha256(args.tone_profile) if args.tone_profile else None,
        "payload_length": args.payload_length,
        "stock_binary_seed": args.stock_binary_seed,
        "reply_length": args.reply_length if args.reply_length is not None else len(RETURN_PAYLOAD),
        "stock_bridge_base": args.stock_bridge_base,
        "verify_disconnect": args.verify_disconnect,
        "disconnect_from": args.disconnect_from,
        "verify_reconnect": args.verify_reconnect,
        "drop_reconnect_offer": args.drop_reconnect_offer,
        "late_caller_write_delay": args.late_caller_write_delay,
        "modem_sha256": file_sha256(args.modem) if args.modem else None,
        "profile_sha256": file_sha256(args.profile) if args.profile else None,
        "expected_burst_sha256": args.expected_sha,
        "corrupt_stock_first": bool(args.corrupt_stock_first),
        "corrupt_stock_after_prefix": bool(args.corrupt_stock_after_prefix),
        "drop_stock_ack": args.drop_stock_ack,
        "drop_linkwise_ack": args.drop_linkwise_ack,
        "rate_reply_pcm_sha256": sha256(args.rate_reply) if args.raise_stock_rate else None,
        "replacement_pcm_sha256": sha256(args.replacement) if args.replacement else None,
    }
    if args.bw500_rx_through_7:
        manifest["bw500_tone_profile_sha256"] = file_sha256(args.bw500_rx_through_7)
    with (args.output / "transcript.log").open("w") as transcript:
        trial = Trial(args, transcript)
        try:
            trial.run()
            if args.bw500_rx_through_7:
                levels = trial.responder_data_levels()
                if not {5, 6, 7}.issubset(levels):
                    raise FixtureFailure(f"expected accepted stock DATA at levels 5, 6 and 7, observed {levels}")
                trial.log("PASS", "observed accepted stock DATA at levels 5, 6 and 7")
            if args.through_level:
                evidence = trial.rate_evidence()
                for role, endpoint in enumerate(evidence):
                    for direction in ("rx", "tx"):
                        if args.through_level not in endpoint[direction]:
                            raise FixtureFailure(
                                f"station {role} {direction}: expected {args.through_level}, observed {endpoint[direction]}")
                if args.corrupt_double_once:
                    sender = int(args.corrupt_double_once == "responder")
                    if not trial.fault_injected:
                        raise BenchFault("sender did not key a two-block burst")
                    levels = evidence[sender]["tx"]
                    if not any(levels[i:i+3] == [13, 12, 13] for i in range(len(levels) - 2)):
                        raise FixtureFailure(f"missing level-12 retry and return to 13: {levels}")
                trial.log("PASS", f"both stations sent and received at level {args.through_level}")
            manifest["result"] = "pass"
        except SpeedLimitedPeer as error:
            manifest["result"] = "blocked"
            manifest["reason"] = str(error)
            trial.log("BLOCKED", error)
        except (BenchFault, FixtureFailure, OSError) as error:
            missing_fault = (args.replacement or args.drop_stock_ack or args.drop_linkwise_ack or args.drop_reconnect_offer) and not trial.fault_injected
            missing_rate_reply = args.raise_stock_rate and not trial.rate_reply_injected
            if isinstance(error, FixtureFailure) and not (missing_fault or missing_rate_reply):
                manifest["result"] = "fail"
            else:
                manifest["result"] = "bench fault"
            manifest["reason"] = str(error)
            trial.log(manifest["result"].upper(), error)
        manifest["phase"] = trial.phase
        if args.bw500_rx_through_7:
            manifest["bw500_responder_accepted_levels"] = trial.responder_data_levels()
        if args.through_level:
            manifest["rate_evidence"] = trial.rate_evidence()
        manifest["measurements"] = trial.measurements
        manifest["expected_sha256"] = [sha256(data) for data in trial.expected_streams] if trial.expected_streams else None
        manifest["received_lengths"] = [len(data) for data in trial.received]
        manifest["received_sha256"] = [sha256(data) for data in trial.received]
        manifest["recorded_audio_seconds"] = {
            role: path.stat().st_size / (4 * SAMPLE_RATE)
            for role in ("caller", "responder")
            if (path := args.output / f"{role}-stream.f32").exists()
        }
        manifest["stock_awgn_records"] = trial.awgn_records["stock"]
        manifest["linkwise_awgn_records"] = trial.awgn_records["linkwise"]
        manifest["fault_injected"] = trial.fault_injected
        manifest["rate_reply_injected"] = trial.rate_reply_injected
        manifest["disconnect_confirmed"] = trial.disconnected
        for role, data in enumerate(trial.received):
            (args.output / f"received-{role}.bin").write_bytes(data)
        (args.output / "result.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return 0 if manifest["result"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
