"""Private, muted, temporary Firefox session for the KK6UC web receiver."""
from contextlib import contextmanager, suppress
import json
from pathlib import Path
import socket
import subprocess
import tempfile
import time

URL = "https://kiwisdr.kk6uc.org/"


class Browser:
    """Minimal synchronous Marionette client on loopback."""

    def __init__(self, sock):
        self.sock = sock
        self.stream = sock.makefile("rb")
        self.seq = 0
        self.read()
        self.cmd("NewSession", {"capabilities": {"alwaysMatch": {}}})

    def read(self):
        size = bytearray()
        while len(size) < 9:
            char = self.stream.read(1)
            if char == b":":
                return json.loads(self.stream.read(int(size)))
            if not char.isdigit():
                raise ValueError("invalid Firefox reply")
            size.extend(char)
        raise ValueError("oversized Firefox reply")

    def cmd(self, method, params):
        self.seq += 1
        message = json.dumps([0, self.seq, "WebDriver:" + method, params]).encode()
        self.sock.sendall(str(len(message)).encode() + b":" + message)
        while True:
            reply = self.read()
            if reply[:2] == [1, self.seq]:
                if reply[2]:
                    raise ValueError("Firefox command failed " + method)
                return reply[3]

    def js(self, script):
        return self.cmd("ExecuteScript", dict(script=script, args=[], newSandbox=True,
                        sandbox=None, line=1, filename="bracket.js"))["value"]

    def nav(self, url):
        self.cmd("Navigate", {"url": url})


@contextmanager
def browser():
    with tempfile.TemporaryDirectory() as profile:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        Path(profile, "user.js").write_text(
            f'user_pref("marionette.port", {port});\nuser_pref("media.volume_scale", "0.0");\n')
        proc = subprocess.Popen(["/usr/bin/firefox", "--headless", "--no-remote",
                                 "--profile", profile, "--marionette", "about:blank"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    raise ValueError("Firefox stopped")
                try:
                    sock = socket.create_connection(("127.0.0.1", port), timeout=15)
                except ConnectionRefusedError:
                    time.sleep(.25)
                    continue
                with sock:
                    session = Browser(sock)
                    try:
                        yield session
                    finally:
                        session.stream.close()
                return
            raise TimeoutError("Firefox startup")
        finally:
            with suppress(ProcessLookupError):
                proc.terminate()
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def available(session):
    session.nav(URL + "status")
    raw = session.js("return document.body.innerText")
    fields = dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
    room = (int(fields["users"]) < int(fields["users_max"]) or
            (int(fields.get("preempt") or 0) > 0 and int(fields.get("ext_api") or 0) > 0))
    return (fields["status"] == "active" and fields["offline"] == "no" and
            fields["ant_connected"] == "1" and room)
