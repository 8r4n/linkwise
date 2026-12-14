"""Offline scripted mission through the real Linkwise stdio server. See README.md."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import resource
import secrets
import select
import signal
import subprocess
import sys
import time

PROTOCOL = "2025-06-18"
READS = {"radio_get_state", "link_get_status", "link_get_session", "link_get_history",
         "link_get_metrics", "link_replay_ranking"}
ACTIONS = {"link_rank_gateways", "link_prepare_candidate", "link_request_session_authorization",
           "link_start_session", "link_abort_session"}
ADMISSION = {"link_prepare_candidate", "link_request_session_authorization", "link_start_session"}
RECEIPT = "receive-only.json"
CASES = {
    "stale": [], "no_route": [], "first": ["completed"],
    "retry": ["failed", "completed"], "cooldown": ["failed", "failed"],
    "timeout": ["timed_out"], "abort": ["aborted"], "stop": ["aborted"],
    "kill": ["interrupted"], "disk_limit": ["interrupted"],
    "release_fault": ["release_unconfirmed"],
}
CHANNELS = ["ALPHA/VARA-HF/PUBLIC/7100000/7101500/500", "BETA/VARA-HF/PUBLIC/7200000/7201500/500"]
POLICIES = ("first", "retry", "cooldown")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def write(path, value):
    with path.open("x") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")


class ReceiveOnly(RuntimeError):
    pass


def check_admission(root, pending=None):
    # Only the original live client can continue its own pending mission.
    if pending is not None:
        if (root / RECEIPT).read_bytes() != pending:
            raise ReceiveOnly("pending receipt changed during the mission")
        return
    # Presence alone denies fresh admission, including unreadable or malformed receipts.
    try:
        (root / RECEIPT).lstat()
    except FileNotFoundError:
        return
    raise ReceiveOnly("unreconciled release receipt blocks shadow admission")


def sync_directory(root):
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def sync_receipt(path, receipt):
    payload = (json.dumps(receipt, sort_keys=True) + "\n").encode()
    with path.open("xb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    return payload


def arm_inhibit(root):
    # Persist uncertainty before the first admission RPC can leave this process.
    pending = sync_receipt(root / RECEIPT, dict(
        mode="receive_only", promotion="blocked", pending_mission=secrets.token_hex(16)))
    sync_directory(root)
    return pending


def persist_inhibit(root, starts, events, pending):
    check_admission(root, pending)
    confirmed = {e["data"]["attempt_id"] for e in events if e["type"] == "attempt"
                 and e["data"]["release_confirmed"] is True}
    unresolved = [s["attempt"]["attempt_id"] for s in starts
                  if s["attempt"]["attempt_id"] not in confirmed]
    if not unresolved:
        return None
    receipt = dict(mode="receive_only", promotion="blocked", unresolved_attempts=unresolved)
    temporary = root / (RECEIPT + ".tmp")
    sync_receipt(temporary, receipt)
    os.replace(temporary, root / RECEIPT)
    sync_directory(root)
    return receipt


def digest(path):
    h = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def fixtures(root, case):
    root.mkdir(mode=0o700)
    now = datetime.now(timezone.utc) - timedelta(seconds=3)
    if case == "stale":
        now -= timedelta(hours=2)
    channels = []
    for i, gateway in enumerate(("ALPHA", "BETA") if case in POLICIES else ("ALPHA",)):
        dial = 7_100_000 + i * 100_000
        channels.append(dict(gateway=gateway, protocol="VARA-HF", service_code="PUBLIC",
                             dial_hz=dial, center_hz=dial + 1500, bandwidth_hz=500,
                             reported_at=(now - timedelta(seconds=i * 60)).isoformat()))
    write(root / "inventory.json", dict(version=1, source="synthetic", complete=True,
                                        as_of=now.isoformat(), channels=channels))
    shadow = dict(scenario_path="scenario.json", prepare_seconds=30, grant_seconds=20,
                  session_seconds=1 if case == "timeout" else 30,
                  cooldown_seconds=300, switch_cost_bp=0)
    write(root / "station.json", dict(
        version=1, inventory_path="inventory.json", forecast_path=None, journal_dir="journal",
        refresh_seconds=300, inventory_max_age_seconds=3600, report_max_age_seconds=3600,
        service_codes=["PUBLIC"], shadow=shadow,
        dial_ranges=[dict(min_hz=7_150_000 if case == "no_route" else 7_000_000,
                          max_hz=7_300_000)]))
    outcomes = {}
    if case in POLICIES or case == "release_fault":
        for i in range(len(channels)):
            success = (case == "first" and i == 0) or (case == "retry" and i == 1)
            outcomes[CHANNELS[i]] = dict(duration_ms=100, modem_connected=True,
                                         client_transfer=success or case == "release_fault",
                                         release_confirmed=case != "release_fault")
    write(root / "scenario.json", dict(version=1, channels=outcomes))


def validate_args(schema, args):
    # The exercised subset uses only required strings or an empty argument map.
    require(schema["type"] == "object" and set(schema.get("required", [])) == set(args),
            "MCP required arguments changed")
    for key, value in args.items():
        require(schema["properties"][key]["type"] == "string" and isinstance(value, str)
                and value, "MCP argument type changed")


class Client:
    pending = None

    def __init__(self, process, root, recovery, trace):
        self.process = process
        self.root = root
        self.trace = trace
        self.buffer = b""
        self.seq = 0
        self.allowed = READS if recovery else READS | ACTIONS
        init = self.rpc("initialize", dict(protocolVersion=PROTOCOL, capabilities={},
                                           clientInfo=dict(name="offline-mission", version="1")))
        require(init["protocolVersion"] == PROTOCOL, "wrong MCP protocol")
        self.send(method="notifications/initialized")
        catalog = self.rpc("tools/list", {})
        tools = {tool["name"]: tool for tool in catalog["tools"]}
        require(not catalog.get("nextCursor") and (READS | ACTIONS) <= tools.keys(),
                "incomplete tool catalogue")
        require(not any("oracle" in t or "evaluation" in t for t in tools),
                "evaluator exposed through MCP")
        self.schemas = {key: tools[key]["inputSchema"] for key in READS | ACTIONS}
        self.status = self.check_radio()

    def send(self, **message):
        self.process.stdin.write((json.dumps(dict(jsonrpc="2.0", **message)) + "\n").encode())
        self.process.stdin.flush()

    def rpc(self, method, params):
        self.seq += 1
        self.send(id=self.seq, method=method, params=params)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if b"\n" not in self.buffer:
                remaining = max(0, deadline - time.monotonic())
                require(select.select([self.process.stdout], [], [], remaining)[0], method + " timeout")
                part = os.read(self.process.stdout.fileno(), 65536)
                require(part and len(self.buffer) + len(part) < 2**20, "closed or oversized response")
                self.buffer += part
                continue
            line, self.buffer = self.buffer.split(b"\n", 1)
            reply = json.loads(line)
            if "id" not in reply:
                continue
            require(reply["id"] == self.seq and "error" not in reply, method + " RPC error")
            return reply["result"]
        raise RuntimeError(method + " timeout")

    def call(self, name, expect="ok", **args):
        if name in ADMISSION:
            check_admission(self.root, self.pending)
        require(name in self.allowed, "tool outside the rehearsal allowlist")
        validate_args(self.schemas[name], args)
        if name in ADMISSION and self.pending is None:
            self.pending = arm_inhibit(self.root)
        result = self.rpc("tools/call", dict(name=name, arguments=args))
        require(not result.get("isError"), name + " failed at transport layer")
        data = result.get("structuredContent") or json.loads(result["content"][0]["text"])
        # The evidence stream deliberately omits error text and local paths.
        event = dict(id=self.seq, tool=name, arguments=args, status=data["status"])
        value = data.get("data")
        if isinstance(value, dict):
            event["observed"] = {k: value[k] for k in (
                "ptt_asserted", "rf_power_fraction", "shadow", "execution", "inhibited",
                "active_attempt_id", "ranking_id", "decision", "prepared_id", "grant_id",
                "attempt_id", "outcome", "matched", "client_transfer", "release_confirmed",
                "cms_accepted", "recipient_delivered") if k in value}
        self.trace.write(json.dumps(event, sort_keys=True) + "\n")
        self.trace.flush()
        require(data["status"] == expect, f"{name} expected {expect}, got {data['status']}")
        return value

    def check_radio(self):
        radio = self.call("radio_get_state")
        status = self.call("link_get_status")
        require(radio["radio_info"] == "Linkwise simulated radio (no hardware connection)"
                and radio["ptt_asserted"] is False and radio["rf_power_fraction"] == 0
                and radio["mode"] == "USB" and status["shadow"] is True
                and status["execution"] == "scripted_shadow", "outside simulated profile")
        return status


@contextmanager
def station(binary, root, recovery=False):
    if not recovery:
        check_admission(root)
    # Drop inherited Linkwise settings, loader hooks and endpoint variables.
    env = dict(HOME=str(root), TMPDIR=str(root), LINKWISE_RADIO_BACKEND="simulated",
               LINKWISE_RADIO_WRITES="false", LINKWISE_OLM_CONFIG=str(root / "station.json"))
    trace_path = root / ("recovery.jsonl" if recovery else "mission.jsonl")
    with subprocess.Popen([binary], cwd=root, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, restore_signals=False) as process:
        try:
            with trace_path.open("x") as trace:
                yield Client(process, root, recovery, trace)
            process.stdin.close()
            code = process.wait(timeout=10)
            require(code == 0 or (not recovery and root.name == "kill" and code == -signal.SIGKILL),
                    f"unexpected server exit {code}")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def start(client, ranking):
    pick = dict(ranking_id=ranking["ranking_id"], channel_id=ranking["decision"]["channel_id"])
    prepared = client.call("link_prepare_candidate", **pick)
    require(prepared["channel_id"] == pick["channel_id"], "prepared a different candidate")
    grant = client.call("link_request_session_authorization", prepared_id=prepared["prepared_id"])
    ids = dict(prepared_id=prepared["prepared_id"], grant_id=grant["grant_id"])
    active = client.call("link_start_session", **ids)
    require(active["outcome"] == "active" and active["simulated"] is True
            and active["channel_id"] == pick["channel_id"]
            and active["ranking_id"] == pick["ranking_id"], "wrong admission")
    again = client.call("link_start_session", **ids)
    require(again["attempt_id"] == active["attempt_id"], "duplicate grant created a second attempt")
    return dict(attempt=active, **ids)


def exercise(client, case, rankings, starts):
    require(client.status["active_attempt_id"] is None and client.status["inhibited"] is False,
            "unexpected initial status")
    for i in range(3):
        rank = client.call("link_rank_gateways")
        rankings.append(rank)
        decision = rank["decision"]
        if case in ("stale", "no_route"):
            expected = (dict(action="wait", reason="inventory_stale_or_partial")
                        if case == "stale" else dict(action="no_route"))
            require(decision == expected, "ineligible route selected")
            client.call("link_prepare_candidate", expect="denied",
                        ranking_id=rank["ranking_id"], channel_id=CHANNELS[0])
            break
        if i == 2:
            require(decision == dict(action="wait", reason="channel_cooldown"), "retry bound")
            break
        require(decision == dict(action="select", channel_id=CHANNELS[i]), "wrong route")
        admitted = start(client, rank)
        starts.append(admitted)
        active = admitted["attempt"]
        handle = dict(attempt_id=active["attempt_id"])
        if case == "kill":
            require(client.check_radio()["active_attempt_id"] == active["attempt_id"],
                    "server no longer active at kill")
            client.process.kill()
            return None
        if case == "stop":
            status = client.check_radio()
            require(status["active_attempt_id"] == active["attempt_id"], "not active at stop")
            return status["inhibited"]  # trigger orderly stdin EOF during an attempt
        if case == "disk_limit":
            # EFBIG on the child's next regular file write. Pipes remain writable.
            pid = client.process.pid
            _, hard = resource.prlimit(pid, resource.RLIMIT_FSIZE)
            resource.prlimit(pid, resource.RLIMIT_FSIZE, (0, hard))
            client.call("link_abort_session", expect="failed", **handle)
        elif case == "abort":
            first = client.call("link_abort_session", **handle)
            require(first == client.call("link_abort_session", **handle), "abort changed on repeat")
        else:
            deadline = time.monotonic() + 10
            while client.call("link_get_session", **handle)["outcome"] == "active":
                require(time.monotonic() < deadline, "terminal result timed out")
                time.sleep(0.05)
        status = client.check_radio()
        if case in ("release_fault", "disk_limit"):
            require(status["inhibited"] is True, "fault failed to inhibit")
            client.call("link_prepare_candidate", expect="denied",
                        ranking_id=rank["ranking_id"], channel_id=CHANNELS[0])
            break
        require(status["inhibited"] is False, "unexpected inhibit")
        terminal = client.call("link_get_session", **handle)
        require(terminal["outcome"] == CASES[case][i], "unexpected shadow result")
        if terminal["outcome"] != "failed":
            break
        require(terminal["client_transfer"] is False and terminal["release_confirmed"] is True,
                "unresolved outcome blocks retry")
    status = client.check_radio()
    require(status["active_attempt_id"] is None, "unfinished operation")
    return status["inhibited"]


def journal(root, profile):
    events = []
    for index, path in enumerate(sorted((root / "journal").glob("*.json")), 1):
        row = json.loads(path.read_bytes())
        require(path.name == f"{index:020d}.json" and row["version"] == 1
                and row["profile_id"] == profile, "journal gap or profile drift")
        events.append(row["event"])
    return events


def verify_attempts(case, starts, events, history, metrics):
    ids = [s["attempt"]["attempt_id"] for s in starts]
    expected = CASES[case]
    sequence = ["preparing", "prepared", "authorized", "started", "attempt"]
    flow = [e for e in events if e["type"] in sequence]
    require([e["type"] for e in flow] == sequence * len(expected)
            and len(set(ids)) == len(expected) == len(starts), "unbalanced attempt sequence")
    closed = [e["data"] for e in flow if e["type"] == "attempt"]
    require([a["outcome"] for a in closed] == expected, "unexpected outcome")
    require(len(history) == len(closed) and all(row in history for row in closed),
            "history disagrees with durable records")
    for index, (admission, end) in enumerate(zip(starts, closed)):
        start_row = admission["attempt"]
        before, prepared, grant, opened = [e["data"] for e in flow[index * 5:index * 5 + 4]]
        require(opened == admission and grant["id"] == admission["grant_id"]
                and before["id"] == prepared["id"] == grant["prepared_id"] == admission["prepared_id"]
                and before["ranking_id"] == prepared["ranking_id"] == start_row["ranking_id"]
                and before["channel_id"] == prepared["channel_id"] == start_row["channel_id"],
                "mismatched preparation, grant or start")
        outcome = end["outcome"]
        for field in ("attempt_id", "ranking_id", "channel_id", "started_at", "scenario_id"):
            require(start_row[field] == end[field], "attempt changed identity")
        require(end["simulated"] is True and end["execution"] == "scripted_shadow"
                and end["ended_at"] and end["cms_accepted"] is None
                and end["recipient_delivered"] is None, "unsupported delivery evidence")
        transfer = {"completed": True, "failed": False, "release_unconfirmed": True}.get(outcome)
        release = None if outcome == "interrupted" else outcome != "release_unconfirmed"
        require(end["client_transfer"] is transfer and end["release_confirmed"] is release
                and end["modem_connected"] is (None if transfer is None else True),
                "unexpected terminal stages")
    require(metrics["simulated"] is True and metrics["attempted"] == len(closed), "attempt count")
    for field, yes, known in [("modem_connected", "modem_connected", "modem_outcome_known"),
                              ("client_transfer", "client_transfer_confirmed", "client_outcome_known")]:
        require(metrics[yes] == sum(a[field] is True for a in closed)
                and metrics[known] == sum(a[field] is not None for a in closed), "metric mismatch")
    return closed


def run_case(binary, root, case):
    fixtures(root, case)
    rankings, starts = [], []
    with station(binary, root) as client:
        profile = client.status["profile_id"]
        write(root / "schemas.json", client.schemas)
        try:
            inhibited = exercise(client, case, rankings, starts)
            pending = client.pending
        finally:
            client.pending = None
    before = journal(root, profile)
    require(pending is not None, "missing pending admission receipt")
    receipt = persist_inhibit(root, starts, before, pending)
    incomplete = sum(e["type"] == "started" for e in before) - sum(
        e["type"] == "attempt" for e in before)
    require(incomplete == int(case in ("disk_limit", "kill")), "unexpected shutdown evidence")
    # Every restart gets a separate read-only client, even if the simulator resets its inhibit.
    with station(binary, root, recovery=True) as audit:
        require(audit.schemas == client.schemas and audit.status["profile_id"] == profile
                and audit.status["active_attempt_id"] is None, "restart mismatch")
        if receipt:
            # Exercise the receipt check with the original grant. Recovery's separate
            # read-only allowlist also prevents dispatch if this regression fails.
            held = starts[-1]
            try:
                audit.call("link_start_session", prepared_id=held["prepared_id"],
                           grant_id=held["grant_id"])
            except ReceiveOnly:
                pass
            else:
                raise RuntimeError("receipt did not block restart admission")
        for ranking in rankings:
            replay = audit.call("link_replay_ranking", ranking_id=ranking["ranking_id"])
            require(replay["matched"] is True and replay["recorded"] == ranking
                    and replay["recomputed"] == ranking, "ranking replay mismatch")
        history = audit.call("link_get_history")
        metrics = audit.call("link_get_metrics")
        for attempt in starts:
            result = audit.call("link_get_session", attempt_id=attempt["attempt"]["attempt_id"])
            require(result in history, "session missing from history")
    events = journal(root, profile)
    require(events[:len(before)] == before, "restart rewrote evidence")
    closed = verify_attempts(case, starts, events, history, metrics)
    unresolved = [a["attempt_id"] for a in closed if a["release_confirmed"] is not True]
    if unresolved:
        require(receipt and receipt["unresolved_attempts"] == unresolved
                and json.loads((root / RECEIPT).read_bytes()) == receipt, "lost release inhibit")
    else:
        # No release was uncertain and the stopped journal, restart and metrics agree.
        require(receipt is None, "unexpected release receipt")
        check_admission(root, pending)
        (root / RECEIPT).unlink()
        sync_directory(root)
    return dict(case=case, recovered_starts=incomplete, decisions=[r["decision"] for r in rankings],
                rankings_matched=len(rankings), attempts=closed, metrics=metrics,
                restart_inhibited=audit.status["inhibited"], restart_client="read_only",
                receipt_denial_verified=receipt is not None,
                inhibited_before_restart=inhibited)


def compare(root, results):
    # Post-hoc evaluator only. Outcomes never enter MCP arguments or the ranking.
    totals = dict(newest_only=0, oldest_only=0, deployed_with_retry=0, oracle_ceiling=0)
    for case in POLICIES:
        answers = json.loads((root / case / "scenario.json").read_bytes())["channels"]
        a, b = [answers[key]["client_transfer"] for key in CHANNELS]
        observed = results[case]["attempts"]
        require(all(row["client_transfer"] == answers[row["channel_id"]]["client_transfer"]
                    for row in observed), "fixture outcome mismatch")
        totals["newest_only"] += a
        totals["oldest_only"] += b
        totals["deployed_with_retry"] += any(row["client_transfer"] for row in observed)
        totals["oracle_ceiling"] += a or b
    return dict(two_route_cases=len(POLICIES), local_transfers=totals)


def run(binary, output):
    require(sys.platform.startswith("linux") and hasattr(resource, "prlimit")
            and signal.getsignal(signal.SIGXFSZ) == signal.SIG_IGN,
            "requires Linux prlimit and inherited SIGXFSZ ignore")
    binary = binary.resolve(strict=True)
    output.mkdir(mode=0o700)
    root = output.resolve()
    manifest = dict(schema="linkwise/offline-mission/v1", binary_sha256=digest(binary),
                    driver_sha256=digest(Path(__file__)), protocol=PROTOCOL,
                    mode="scripted_shadow", promotion="blocked", expected=CASES,
                    max_attempts_per_case=2, cms_and_delivery="unknown")
    write(root / "plan.json", manifest)
    results = {}
    for case in CASES:
        try:
            results[case] = run_case(binary, root / case, case)
        except Exception as error:
            raise RuntimeError(f"{case}: {error}") from error
    require(digest(binary) == manifest["binary_sha256"], "binary changed")
    attempts = [row for result in results.values() for row in result["attempts"]]
    require(len(attempts) == len({row["attempt_id"] for row in attempts}), "reused attempt ID")
    summary = dict(promotion="blocked", cases=len(results), attempts=len(attempts),
                   rankings_matched=sum(r["rankings_matched"] for r in results.values()),
                   receipt_denials=sum(r["receipt_denial_verified"] for r in results.values()),
                   unknown_release=sum(a["release_confirmed"] is None for a in attempts),
                   failed_release=sum(a["release_confirmed"] is False for a in attempts),
                   unknown_recipient=len(attempts), comparison=compare(root, results))
    write(root / "report.json", dict(summary=summary, results=results))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="trusted local linkwise binary")
    parser.add_argument("output", type=Path, help="new private evidence directory")
    args = parser.parse_args()
    print(json.dumps(run(args.binary, args.output), sort_keys=True))
