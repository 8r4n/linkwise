#!/usr/bin/env python3
"""Exercise linkwise chat --varac against a synthetic text peer over virtual BW500."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
import re
import runpy
import select
import socket
import threading
import time


chat = runpy.run_path(str(Path(__file__).with_name("test-varac-chat.py")))
bench = chat["bench"]
LOCAL, PEER = "AA1AA", "BB2BB"
WAIT = 75


def record(text):
    body = text.encode("ascii")
    return str(len(body)).encode("ascii") + b" " + body


def message(call, text):
    return f"<{call:9}   > {text}"


class Terminal(chat["Chat"]):
    def hidden(self, *texts):
        with self.changed:
            for text in texts:
                if text.encode() in self.output:
                    raise AssertionError(f"unexpected terminal output {text!r}")


class Peer:
    """Independent application endpoint on the default Linkwise host sockets."""
    def __init__(self, stack, ports):
        self.cmd, self.data, self.audio = bench.connect_station(stack, ports)
        self.data.settimeout(WAIT)
        self.audio.settimeout(WAIT)

    def notice(self, deadline):
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("peer modem reply timed out")
            self.cmd.settimeout(left)
            line = bench.read_line(self.cmd)
            if line != b"IAMALIVE\r":
                return line

    def expect(self, text):
        line = self.notice(time.monotonic() + WAIT)
        if line != text.encode("ascii") + b"\r":
            raise AssertionError(f"expected {text!r}, received {line!r}")

    def command(self, text):
        self.cmd.sendall(text.encode("ascii") + b"\r")
        self.expect("OK")

    def send(self, payload):
        # Wait for the entire write to drain before sending the next fragment.
        self.data.sendall(payload)
        deadline = time.monotonic() + WAIT
        previous = drained = 0
        while drained < len(payload):
            line = self.notice(deadline)
            match = re.fullmatch(rb"BUFFER (\d+)\r", line)
            if not match:
                raise AssertionError(f"unexpected peer buffer notice {line!r}")
            current = int(match[1])
            drained += max(0, previous - current)
            previous = current
        if previous or drained != len(payload):
            raise AssertionError("inconsistent peer buffer accounting")

    def quiet(self, seconds=0.3):
        if select.select([self.data], [], [], seconds)[0]:
            raise AssertionError(f"unsolicited peer DATA or EOF {self.data.recv(100)!r}")

    def receive_line(self, terminal, text):
        terminal.enter(text)
        expected = record(text)
        received = bench.read_exact(self.data, len(expected))
        if received != expected:
            raise AssertionError(f"expected {expected!r}, received {received!r}")
        terminal.rows(message(LOCAL, text), "Modem acknowledged queued text")
        self.quiet()


def local_calls(terminal, peer):
    peer.command("LISTEN ON")
    terminal.enter(f"/connect {PEER}")
    peer.expect(f"CONNECTED {LOCAL} {PEER} 500")
    terminal.rows("Connected at BW500", f"connected {PEER} | listen off")
    peer.quiet()
    peer.receive_line(terminal, "First line from the terminal")

    # One write containing two complete records. No more caller input until
    # the remote station's delayed reply is visible at the terminal.
    peer.send(record(f"de {PEER} <S:VC>") + record("&IT&"))
    terminal.rows(f"VarAC sign-on from {PEER} (unverified)", " | peer typing")
    peer.quiet(1.0)
    reply = "Delayed reply " + " ".join(f"item{i:02}" for i in range(45)) + " complete"
    wire = record(reply)
    peer.send(wire[:1])
    peer.send(wire[1:72])
    terminal.hidden("Delayed reply")
    peer.send(wire[72:])
    terminal.rows(message(PEER, reply), f"listen off | {PEER} |")

    offer = "<SF:blocked.bin.VarAC_gzip|12|" + "A" * 64 + ">"
    peer.send(record("<Q>") + record(offer) + record("~LWP1~blocked-pki") +
              record("de XX9XX <S:VC>") + record("Still on the same call"))
    unavailable = "Unsupported service in VarAC text mode"
    terminal.rows("VarAC requested a frequency change", unavailable, unavailable,
                  "Ignored a sign-on", message(PEER, "Still on the same call"))
    terminal.enter("/sendfile no-local-file")
    terminal.rows("Still on the same call", "Unavailable in VarAC text mode")
    peer.quiet()

    # A single PTY write crosses the Unix 1,024-byte input buffer with
    # Enter still unread. Never use a second key to flush that submission.
    full = "".join(f"word{i:03} " for i in range(128)).rstrip() + "."
    assert len(full) == 1024
    peer.receive_line(terminal, full)
    terminal.enter(full + "!")
    terminal.rows("enter 1–1024 bytes of text", "> " + full + "!")
    peer.quiet()
    terminal.enter("\x15/who")
    terminal.rows(f"Peer: {PEER} (connected)")
    print("Full-length paste passed. The longer draft stayed local.", flush=True)

    # Only the first of these two records is complete. Dropping the second
    # must be visible and its bytes must never seed the next call.
    peer.send(record("Before interruption") + b"14 Partial")
    terminal.rows(message(PEER, "Before interruption"))
    terminal.enter("/disconnect")
    peer.expect("DISCONNECTED")
    terminal.rows("Incomplete incoming record discarded.", f"{PEER} left the chat")
    terminal.hidden("Partial")
    terminal.enter("/who")
    terminal.rows("No peer connected.")
    peer.quiet()
    print("Local caller passed merged sign-on and typing, idle split reply and disconnect.",
          flush=True)


def peer_calls(terminal, peer):
    peer.command("LISTEN OFF")
    terminal.enter("/listen on")
    terminal.rows("idle | listen on")
    peer.command(f"CONNECT {PEER} {LOCAL}")
    peer.expect(f"CONNECTED {PEER} {LOCAL} 500")
    terminal.rows("Connected at BW500", f"connected {PEER} | listen on")
    peer.quiet()
    peer.send(record("&IT&") + record("New call from the peer"))
    terminal.rows(message(PEER, "New call from the peer"))
    peer.quiet(1.0)
    peer.receive_line(terminal, "Reply after reconnect " + "east west " * 20 + "end")
    terminal.enter("caf\u00e9")
    terminal.rows("VarAC text mode accepts printable ASCII")
    peer.quiet()
    peer.command("DISCONNECT")
    peer.expect("DISCONNECTED")
    terminal.rows(f"{PEER} disconnected", "idle | listen on")
    terminal.enter("\x15/who")  # Ctrl-U discards any rejected draft.
    terminal.rows(f"{PEER} disconnected", "No peer connected.")
    peer.quiet()
    print("Peer caller passed reconnect, idle terminal reply and remote disconnect.", flush=True)


def open_pair(stack, args, *, relay=True):
    local, remote = [bench.start_station(stack, args.modem, args.profile, call, 500)
                     for call in (LOCAL, PEER)]
    audio = stack.enter_context(socket.create_connection(("127.0.0.1", local[2]), timeout=WAIT))
    peer = Peer(stack, remote)
    for command in (f"MYCALL {PEER}", "P2P SESSION", "BW500", "LISTEN OFF"):
        peer.command(command)
    terminal = Terminal(stack, args.cli, LOCAL, local, options=("--varac",))
    if relay:
        for source, target in ((audio, peer.audio), (peer.audio, audio)):
            threading.Thread(target=chat["relay"], args=(source, target), daemon=True).start()
    return terminal, peer, audio


def drop_incomplete(args):
    with ExitStack() as stack:
        terminal, peer, audio = open_pair(stack, args)
        peer.command("LISTEN ON")
        terminal.enter(f"/connect {PEER}")
        peer.expect(f"CONNECTED {LOCAL} {PEER} 500")
        terminal.rows("Connected at BW500")
        peer.send(record("Before cable loss") + b"14 Partial")
        terminal.rows(message(PEER, "Before cable loss"))
        audio.shutdown(socket.SHUT_RDWR)
        if terminal.process.wait(timeout=10) <= 0:
            raise AssertionError("expected an error exit on cable loss")
        terminal.hidden("Partial")
        terminal.expect("Incomplete incoming record discarded.", seconds=10)
    print("Cable loss reported an incomplete incoming record.", flush=True)


def drop_pending(args):
    with ExitStack() as stack:
        terminal, peer, audio = open_pair(stack, args, relay=False)
        peer.command("LISTEN ON")
        terminal.enter(f"/connect {PEER}")
        # Relay only the six setup bursts, as in bench.establish_bw500.
        # Withholding all further bursts guarantees no acknowledgment can race the cut.
        for source, target in ((audio, peer.audio), (peer.audio, audio)) * 3:
            target.sendall(bench.waveform(source))
        peer.expect(f"CONNECTED {LOCAL} {PEER} 500")
        terminal.rows("Connected at BW500")
        text = "Unconfirmed test message"
        terminal.enter(text)
        terminal.rows(message(LOCAL, text), " | TX pending")
        audio.shutdown(socket.SHUT_RDWR)
        if terminal.process.wait(timeout=10) <= 0:
            raise AssertionError("expected an error exit on cable loss")
        terminal.hidden("Modem acknowledged queued text")
        terminal.expect("unconfirmed", seconds=10)
        peer.quiet()
    print("Cable loss left pending text unconfirmed.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cli", type=Path)
    parser.add_argument("modem", type=Path)
    parser.add_argument("profile", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("use Python with assertions enabled")
    for name, path in vars(args).items():
        print(name, sha256(path.read_bytes()).hexdigest(), flush=True)
    with ExitStack() as stack:
        terminal, peer, _ = open_pair(stack, args)
        terminal.enter("/who")  # Ensure Crossterm is polling before the first resize.
        terminal.expect("No peer connected.")
        terminal.resize(1100, rows=48)  # Keep long lines intact for exact display checks.
        terminal.expect("\x1b[47;1H> ")  # Wait for the resized prompt before typing.
        local_calls(terminal, peer)
        peer_calls(terminal, peer)
        terminal.hidden("&IT&", "<S:VC>", "<Q>", "blocked.bin", "blocked-pki", "File 1 offered")
        terminal.quit()
    drop_incomplete(args)
    drop_pending(args)
    print("Passed both directions with the synthetic text peer. No stock client was run.")


if __name__ == "__main__":
    main()
