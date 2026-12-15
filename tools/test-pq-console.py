"""Windows-only console driver for test-pq-chat.py's two-client smoke tests.

Run the controller in a DETACHED_PROCESS with all three standard handles
redirected. Only one thread may drive these consoles. Matches current visible
text, not scrollback. Use distinct probes in each direction. This adapter does
not implement the Unix resize, raw-byte or transcript tests.
"""

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
import msvcrt
import os
import subprocess
import time


class Input(c.Structure):
    """INPUT_RECORD with the KEY_EVENT_RECORD variant of the union."""
    _fields_ = [("event", w.WORD), ("down", w.BOOL), ("repeat", w.WORD),
                ("key", w.WORD), ("scan", w.WORD), ("unit", w.WORD), ("flags", w.DWORD)]


class Screen(c.Structure):
    _fields_ = [("size", w._COORD), ("cursor", w._COORD), ("attributes", w.WORD),
                ("window", w.SMALL_RECT), ("maximum", w._COORD)]


kernel = c.WinDLL("kernel32", use_last_error=True)


def api(name, *args):
    fn = getattr(kernel, name)
    fn.argtypes, fn.restype = args, w.BOOL

    def checked(*values):
        if not fn(*values):
            raise c.WinError(c.get_last_error())
    return checked


attach = api("AttachConsole", w.DWORD)
detach = api("FreeConsole")
mode = api("GetConsoleMode", w.HANDLE, w.LPDWORD)
write = api("WriteConsoleInputW", w.HANDLE, c.POINTER(Input), w.DWORD, w.LPDWORD)
info = api("GetConsoleScreenBufferInfo", w.HANDLE, c.POINTER(Screen))
read = api("ReadConsoleOutputCharacterW", w.HANDLE, w.LPWSTR, w.DWORD, w._COORD, w.LPDWORD)


def snapshot():
    # Open CONOUT$ anew on each poll to follow the alternate screen switch.
    fd = os.open("CONOUT$", os.O_RDONLY)
    try:
        handle = msvcrt.get_osfhandle(fd)
        s, count = Screen(), w.DWORD()
        info(handle, c.byref(s))
        n = s.size.X * (s.window.Bottom - s.window.Top + 1)
        assert 0 < n <= 1_048_576, f"unexpected console size {n}"
        cells = c.create_unicode_buffer(n)
        read(handle, cells, n, w._COORD(0, s.window.Top), c.byref(count))
        return cells[:count.value]
    finally:
        os.close(fd)


class Chat:
    def __init__(self, stack, cli, callsign, ports, options=()):
        startup = subprocess.STARTUPINFO()
        startup.dwFlags = subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
        self.process = subprocess.Popen(
            [cli, "chat", *options, callsign, *map(str, ports[:2])],
            creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=startup)
        stack.callback(self.stop)
        self.expect("Attached to Linkwise modem", seconds=20)

    def stop(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=10)

    @contextmanager
    def console(self):
        # Never detach an inherited console or accept a caller-supplied PID.
        deadline = time.monotonic() + 5
        while self.process.poll() is None:
            try:
                attach(self.process.pid)
                break
            except OSError as exc:
                # A live child can transiently report ERROR_INVALID_FUNCTION
                # or ERROR_INVALID_HANDLE, including between screen polls.
                # Retry only the attachment, never the operation after yield.
                if exc.winerror not in (1, 6):
                    raise
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise
                time.sleep(min(0.05, remaining))
                if time.monotonic() >= deadline:
                    raise
        else:
            raise AssertionError(f"chat exited early ({self.process.returncode})")
        try:
            yield
        finally:
            detach()

    def expect(self, text, seconds=45):
        deadline = time.monotonic() + seconds
        with self.console():
            while True:
                display = snapshot()
                if text in display:
                    return
                if self.process.poll() is not None or time.monotonic() >= deadline:
                    raise AssertionError(f"missing {text!r} on console {display.rstrip()[-1500:]!r}")
                time.sleep(0.05)

    def enter(self, text):
        with self.console():
            fd = os.open("CONIN$", os.O_RDWR)
            try:
                handle = msvcrt.get_osfhandle(fd)
                bits, count = w.DWORD(), w.DWORD()
                mode(handle, c.byref(bits))
                assert bits.value & 7 == 0, "chat did not enter raw mode"
                # VK_PACKET for UTF-16 input, VK_RETURN for submission.
                units = memoryview((text + "\r").encode("utf-16-le")).cast("H")
                events = (Input * (2 * len(units)))(*(
                    Input(1, down, 1, 13 if u == 13 else 0xE7, 0, u, 0)
                    for u in units for down in (1, 0)))
                write(handle, events, len(events), c.byref(count))
                assert count.value == len(events), "partial key write"
            finally:
                os.close(fd)

    def quit(self):
        self.enter("/quit")
        assert self.process.wait(timeout=10) == 0, "chat failed to quit"
