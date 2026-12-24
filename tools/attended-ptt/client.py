"""One foreground MCP client. No automatic reconnect or second burst."""

import argparse
import json
import os
import select
import subprocess
import time

from station import MODEM, ROOT, PAIR, approved_dial, require


class Client:
    def __init__(self, binary, endpoint, audit):
        self.proc = subprocess.Popen(
            [str(binary)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=dict(
                LINKWISE_RADIO_BACKEND="attended",
                LINKWISE_ATTENDED_SOCKET=str(endpoint),
                LINKWISE_AUDIT_PATH=str(audit),
            ),
        )
        self.seq = 0

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(1)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdout.close()

    def rpc(self, method, params, reply=True):
        self.seq += 1
        msg = dict(jsonrpc="2.0", method=method, params=params)
        if reply:
            msg["id"] = self.seq
        self.proc.stdin.write(json.dumps(msg).encode() + b"\n")
        self.proc.stdin.flush()
        if reply:
            require(select.select([self.proc.stdout], [], [], 2)[0], "MCP timeout")
            response = json.loads(self.proc.stdout.readline())
            require(response.get("id") == self.seq, "wrong MCP reply")
            return response["result"]

    def initialize(self):
        self.rpc(
            "initialize",
            dict(
                protocolVersion="2025-06-18",
                capabilities={},
                clientInfo=dict(name="attended", version="1"),
            ),
        )
        self.rpc("notifications/initialized", {}, False)

    def call(self, name, **args):
        reply = self.rpc("tools/call", dict(name=name, arguments=args))
        result = reply.get("structuredContent") or json.loads(reply["content"][0]["text"])
        require(result["status"] == "ok", str(result["errors"]))
        return result["data"]

    def start(self, frame_id, purpose, sha256, dial_hz=None):
        expected_hz = approved_dial(purpose, dial_hz)
        status = self.call("link_get_ptt_session")["attended"]
        require(
            status["phase"] == "armed"
            and status["frame_id"] == frame_id
            and status["purpose"] == purpose
            and status["sha256"] == sha256,
            "wrong arm, purpose or reference",
        )
        state = self.call("radio_get_state")
        require(
            state["ptt_asserted"] is False
            and state["frequency_hz"] == expected_hz
            and state["mode"] == "USB",
            "preflight mismatch",
        )
        sid = status["session_id"]
        permit = self.call(
            "link_request_ptt_permit",
            session_id=sid,
            expected_state_revision=state["state_revision"],
        )
        require(permit["session_id"] == sid, "permit mismatch")
        self.call(
            "radio_ptt_request",
            action="key_up",
            session_id=sid,
            transmit_permit_id=permit["transmit_permit_id"],
        )
        return self.call("link_get_ptt_session")["attended"]

    def monitor(self, status):
        while status["phase"] == "keyed":
            time.sleep(0.075)
            status = self.call(
                "link_attended_heartbeat",
                session_id=status["session_id"],
                nonce=status["heartbeat_nonce"],
            )
        return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--one-burst", required=True, metavar="FRAME_ID")
    parser.add_argument("--purpose", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--dial-hz", type=int)
    args = parser.parse_args()
    os.umask(0o077)
    client = Client(MODEM, ROOT / "operator.sock", ROOT / "mcp.jsonl")
    try:
        client.initialize()
        result = client.monitor(
            client.start(args.one_burst, args.purpose, args.sha256, args.dial_hz)
        )
        print(json.dumps(result), flush=True)
        require(
            result["ptt_released"]
            and result["phase"] == "closed"
            and (result["audio_complete"] or args.purpose in ("dummy-silent", "dummy-alc", "dummy-alc-muted", *PAIR)),
            "check station locally, session fault",
        )
    finally:
        client.close()


if __name__ == "__main__":
    main()
