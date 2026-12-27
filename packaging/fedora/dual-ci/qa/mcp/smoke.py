#!/usr/bin/env python3
"""Exercise Linkwise's MCP stdio server with a private simulated radio."""
import argparse
import json
from pathlib import Path
import select
import subprocess
import tempfile


def probe(binary):
    with tempfile.TemporaryDirectory() as home, subprocess.Popen(
        [str(binary.resolve(strict=True))], cwd=home, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, text=True, encoding="utf-8",
        env={"HOME": home, "LINKWISE_RADIO_BACKEND": "simulated"},
    ) as proc:
        def call(method, params, number=None):
            request = {"jsonrpc": "2.0", "method": method, "params": params}
            if number is not None:
                request["id"] = number
            print(json.dumps(request), file=proc.stdin, flush=True)
            if number is None:
                return
            if not select.select([proc.stdout], [], [], 15)[0]:
                raise TimeoutError(method)
            response = json.loads(proc.stdout.readline())
            if response.get("id") != number or "result" not in response:
                raise RuntimeError(response)
            return response["result"]

        try:
            info = call("initialize", {
                "protocolVersion": "2025-11-25", "capabilities": {},
                "clientInfo": {"name": "linkwise-rpm-test", "version": "1"},
            }, 1)
            call("notifications/initialized", {})
            tools = call("tools/list", {}, 2)["tools"]
            names = sorted(tool["name"] for tool in tools)
            if "radio_get_state" not in names or "radio_get_controls" not in names:
                raise RuntimeError(names)
            result = call("tools/call", {"name": "radio_get_state", "arguments": {}}, 3)
            state = result["structuredContent"]
            if result.get("isError") or state["status"] != "ok" or state["data"]["ptt_asserted"] is not False:
                raise RuntimeError(state)
            proc.stdin.close()
            if proc.wait(timeout=10):
                raise RuntimeError("server exited unsuccessfully")
            return {"protocol": info["protocolVersion"], "tools": names,
                    "radio_get_state": state["status"], "ptt_asserted": False}
        finally:
            if proc.poll() is None:
                proc.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("linkwise", type=Path)
    print(json.dumps(probe(parser.parse_args().linkwise), sort_keys=True, indent=2))
