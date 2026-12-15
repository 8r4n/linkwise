#!/usr/bin/env python3
"""Exercise both chat terminals over the Linkwise BW500 waveform bench (Unix PTY)."""
import argparse
from contextlib import ExitStack
import errno
import fcntl
import importlib.util
import os
from pathlib import Path
import pty
import re
import signal
import socket
import struct
import subprocess
import sys
import termios
import threading

spec = importlib.util.spec_from_file_location(
    "waveform_bench", Path(__file__).with_name("test-virtual-bw500.py")
)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def terminal_settings(fd, baseline, endpoint):
    """Observe terminal settings without reading input or writing attributes."""
    attrs = termios.tcgetattr(fd)
    # XNU sets PENDIN on return to canonical mode. FIONREAD asks the line
    # discipline to process pending input, including an empty queue. Never
    # mask that flag or any other difference in the final comparison.
    if (sys.platform == "darwin" and attrs[3] & termios.PENDIN
            and not baseline[3] & termios.PENDIN and attrs[3] & termios.ICANON):
        print(f"{endpoint}: Darwin PENDIN after canonical restore, querying input count",
              flush=True)
        fcntl.ioctl(fd, termios.FIONREAD, struct.pack("i", 0))
        attrs = termios.tcgetattr(fd)
    return attrs


def check_restored(actual, baseline, endpoint):
    if actual != baseline:
        names = ("iflag", "oflag", "cflag", "lflag", "ispeed", "ospeed")
        fields = [f"{name} xor {a ^ b:#x}" for name, a, b in zip(names, actual, baseline)
                  if a != b]
        cc = [i for i, (a, b) in enumerate(zip(actual[6], baseline[6])) if a != b]
        raise AssertionError(f"{endpoint} terminal mismatch: {fields}, cc indices {cc}")


class Chat:
    def __init__(self, stack, cli, callsign, ports, options=()):
        self.pty, slave = pty.openpty()
        stack.callback(os.close, self.pty)
        stack.callback(os.close, slave)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 85, 0, 0))
        self.baseline = termios.tcgetattr(slave)
        self.master_baseline = termios.tcgetattr(self.pty)
        self.slave = slave
        self.process = subprocess.Popen(
            [cli, "chat", *options, callsign, *map(str, ports[:2])],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            # Crossterm otherwise reads the launching terminal's size from /dev/tty.
            start_new_session=True,
        )
        stack.callback(self.stop)
        self.output = bytearray()
        self.changed = threading.Condition()
        self.eof = False
        threading.Thread(target=self.read, daemon=True).start()
        self.expect("Attached to Linkwise modem")
        # Negative control on the actual raw terminal. An unchanged or
        # accidentally disabled comparison must fail before any chat input.
        raw = terminal_settings(slave, self.baseline, "active slave")
        if raw[3] & termios.ICANON:
            raise AssertionError("chat did not enter raw mode")
        try:
            check_restored(raw, self.baseline, "active slave")
        except AssertionError:
            pass
        else:
            raise AssertionError("restoration check accepted a raw terminal")

    def stop(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()

    def enter(self, text):
        os.write(self.pty, text.encode() + b"\r")

    def resize(self, columns, rows=24):
        with self.changed:
            self.output.clear()
            fcntl.ioctl(self.slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
            self.process.send_signal(signal.SIGWINCH)

    def read(self):
        try:
            while data := os.read(self.pty, 65536):
                with self.changed:
                    self.output.extend(data)
                    self.changed.notify_all()
        except OSError:
            pass
        finally:
            with self.changed:
                self.eof = True
                self.changed.notify_all()

    def expect(self, text, seconds=45):
        needle = text.encode()
        with self.changed:
            self.changed.wait_for(lambda: self.eof or needle in self.output, seconds)
            index = self.output.find(needle)
            if index < 0:
                raise AssertionError(f"Missing {text!r} in terminal tail {self.output[-2000:]!r}")
            del self.output[:index + len(needle)]

    def rows(self, *texts):
        """Match in order within one redraw, so old notices cannot confirm new text."""
        pattern = re.compile(b".*?".join(re.escape(t.encode()) for t in texts), re.DOTALL)

        def ready():
            start = self.output.rfind(b"\x1b[2J")
            return self.eof or pattern.search(self.output, max(0, start))

        with self.changed:
            if not self.changed.wait_for(ready, 75) or self.eof:
                raise AssertionError(f"missing {texts!r} in terminal tail {self.output[-1500:]!r}")

    def quit(self):
        self.enter("/quit")
        assert self.process.wait(timeout=10) == 0
        try:
            restored = terminal_settings(self.slave, self.baseline, "slave")
        except termios.error as error:
            # Darwin can revoke the slave on session exit. The master still
            # exposes the terminal settings shared by both descriptors.
            if error.args[0] != errno.ENOTTY:
                raise
            restored = terminal_settings(self.pty, self.master_baseline, "master")
            check_restored(restored, self.master_baseline, "master")
        else:
            check_restored(restored, self.baseline, "slave")


def relay(source, destination):
    try:
        while True:
            destination.sendall(bench.waveform(source))
    except (OSError, EOFError):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cli")
    parser.add_argument("modem")
    parser.add_argument("profile")
    parser.add_argument("--host-profile", choices=("linkwise-v1", "varac-v1"),
                        help="select the virtual modem profile at both Linkwise endpoints")
    args = parser.parse_args()
    local, peer = "KN6MQS-15", "BB2BB"
    with ExitStack() as stack:
        ports = [bench.start_station(stack, args.modem, args.profile, call, 500,
                                     host_profile=args.host_profile)
                 for call in (local, peer)]
        audio = [stack.enter_context(socket.create_connection(("127.0.0.1", p[2]))) for p in ports]
        for source, target in (audio, audio[::-1]):
            threading.Thread(target=relay, args=(source, target), daemon=True).start()

        a = Chat(stack, args.cli, local, ports[0])
        b = Chat(stack, args.cli, peer, ports[1])
        b.enter("/listen on")
        b.expect("Listening enabled")
        a.enter(f"/connect {peer}")
        a.expect("Connected at BW500")
        b.expect("Connected at BW500")
        a.expect(f"{peer} joined the chat")
        b.expect(f"{local} joined the chat")
        for terminal in (a, b):
            terminal.expect("Chat v2 ready")
        a.enter("/who")
        a.expect(f"You: {local}")
        a.expect(f"Peer: {peer} (connected)")

        # Each former control string must arrive as one ordinary line.
        # Check each modem acknowledgment after its own message, in one redraw.
        lines = ("&IT&", "<SFAB>", "Linkwise first message quoting &IT& and <SFAB>")
        for seq, text in enumerate(lines, 1):
            a.enter(text)
            b.expect(f"<{local:9}   > {text}")
            a.rows(f"<{local:9}   > {text}", f"Modem acknowledged queued text #{seq}")
        b.enter("A longer reply " + "radio " * 40 + "END-OF-REPLY")
        a.rows("Peer received through #3")
        a.expect(f"<{peer:9}   > A longer reply")
        a.expect("END-OF-REPLY")
        b.rows("END-OF-REPLY", "Modem acknowledged queued text #1")
        a.enter("/ack")
        b.expect("Peer received through #1")
        for columns, first_row in [
            (120, "A longer reply" + " radio" * 15),
            (40, "A longer reply radio"),
            (24, "A longer"),
            (16, ""),
        ]:
            a.resize(columns, rows=42)
            prefix = f"<{peer:9}   >"
            expected = f"{prefix} {first_row}" if first_row else prefix
            a.expect(expected + "\x1b[")
            a.expect("END-OF-REPLY")
        a.resize(85)
        # Wait for the restored 24-row screen. A keystroke arriving alongside
        # SIGWINCH can be swallowed by the terminal's resize handling.
        a.expect("\x1b[23;1H> ")
        a.enter("/disconnect")
        a.expect(f"{peer} left the chat")
        b.expect(f"{local} disconnected")
        a.enter("/who")
        a.expect("No peer connected.")

        a.enter("/listen on")
        a.expect(" | listen on | ")
        b.enter(f"/connect {local}")
        # A ready notice in the old scrollback cannot prove a fresh handshake.
        b.rows(f"{local} disconnected", "Chat v2 ready", f" | connected {local} | listen on")
        a.rows(f"{peer} left the chat", "Chat v2 ready", f" | connected {peer} | listen on")
        b.enter("Text after reconnect")
        b.expect(f"<{peer:9}   > Text after reconnect")
        b.enter("/disconnect")
        a.expect(f"<{peer:9}   > Text after reconnect")
        # The peer displayed the text but had no opportunity to answer or /ack.
        b.rows(f"<{peer:9}   > Text after reconnect", "Modem acknowledged queued text #1",
               f"{local} left the chat", "Delivery unconfirmed. Nothing will be resent.")
        a.expect(f"{peer} disconnected")
        for terminal in (a, b):
            terminal.quit()
    print("BW500 chat passed in both call directions with reconnect and terminal restoration.")


if __name__ == "__main__":
    main()
