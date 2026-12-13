"""Run one LWN1 transfer over two actual virtual BW500 modem service engines."""
import argparse
import contextlib
import hashlib
import importlib.util
import json
import socket
import subprocess
import tempfile
from pathlib import Path
from threading import Thread
from time import monotonic

helper = Path(__file__).resolve().parents[3] / "tools/test-virtual-bw500.py"
spec = importlib.util.spec_from_file_location("fixture", helper)
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


def pump(a, b):
    try:
        while chunk := a.recv(65536):
            b.sendall(chunk)
    except OSError:
        pass


def proxy(stack, data):
    listener = stack.enter_context(socket.socket())
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)

    def serve():
        peer, _ = listener.accept()
        with peer:
            Thread(target=pump, args=(data, peer), daemon=True).start()
            pump(peer, data)

    Thread(target=serve, daemon=True).start()
    return f"127.0.0.1:{listener.getsockname()[1]}"


def main(binary, modem, profile, root):
    payload = bytes(range(32))
    file = root / "payload"
    file.write_bytes(payload)
    db1, db2 = root / "A", root / "B"
    ident = subprocess.check_output([binary, "submit", db1, "A", "B", file, "600"]).decode().strip()
    with contextlib.ExitStack() as stack:
        a = fixture.attach(stack, modem, profile, "KN6MQS", 500)
        b = fixture.attach(stack, modem, profile, "0000", 500)
        start = monotonic()
        fixture.establish_bw500(a, b, peer_call="0000")
        connect_s = monotonic() - start
        for sock in (*a, *b):
            sock.settimeout(None)
        for x, y in [(a[2], b[2]), (b[2], a[2])]:
            Thread(target=pump, args=(x, y), daemon=True).start()
        recv = stack.enter_context(subprocess.Popen([binary,"receive-stream",db2,"B",proxy(stack,b[1])],stdout=subprocess.PIPE))
        stack.callback(lambda: recv.kill() if recv.poll() is None else None)
        start = monotonic()
        subprocess.run([binary,"send",db1,"A",ident,proxy(stack,a[1])],check=True,timeout=130)
        recv.communicate(timeout=10)
        assert recv.returncode==0
        assert subprocess.check_output([binary,"read",db2,"B",ident])==payload
        print(json.dumps(dict(connect_s=connect_s,transfer_s=monotonic()-start,
            payload_bytes=len(payload),payload_sha256=hashlib.sha256(payload).hexdigest(),
            modem_sha256=hashlib.sha256(modem.read_bytes()).hexdigest(),
            profile_sha256=hashlib.sha256(profile.read_bytes()).hexdigest(),paced=False)))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("binary","modem","profile"):
        parser.add_argument(name,type=Path)
    parser.add_argument("--paced", action="store_true", help="run paced calibration with retained evidence")
    parser.add_argument("--output", type=Path, help="new evidence directory, required with --paced")
    parser.add_argument("--payload-bytes", type=int, default=32, help="binary payload size (1–4096 for calibration)")
    parser.add_argument("--sender-role", choices=("caller", "responder"), default="caller")
    parser.add_argument("--fault", choices=("clean", "lost_sync"), default="clean")
    parser.add_argument("--split", choices=("train", "heldout"), default="train")
    parser.add_argument("--trial-id", default="trial")
    parser.add_argument("--timeout", type=float, default=300, help="seconds per setup, transfer and teardown stage")
    a=parser.parse_args()
    if a.paced:
        if a.output is None or not 1 <= a.payload_bytes <= 4096 or not 0 < a.timeout <= 3600:
            parser.error("--paced requires --output, payload size 1–4096 and timeout 0–3600 seconds")
        import paced_modem
        result = paced_modem.run(a.binary.resolve(), a.modem.resolve(), a.profile.resolve(),
                                 a.output.resolve(), a.payload_bytes, a.sender_role, a.fault,
                                 a.split, a.trial_id, a.timeout)
        print(json.dumps(result, sort_keys=True))
        raise SystemExit(0)
    with tempfile.TemporaryDirectory() as t:
        main(a.binary.resolve(),a.modem.resolve(),a.profile.resolve(),Path(t))
