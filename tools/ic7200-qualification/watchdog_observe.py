"""Passively sample the AGX Xavier watchdog IRQ. Never open a watchdog device."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time


def irq_total(text):
    rows = text.splitlines()
    if not rows:
        raise ValueError("empty interrupt table")
    cpus = rows[0].split()
    matches = [row.split() for row in rows[1:] if row.endswith("30c0000.watchdog")]
    if not cpus or not all(cpu.startswith("CPU") for cpu in cpus) or len(matches) != 1:
        raise ValueError("expected one Tegra watchdog IRQ and CPU counters")
    counts = matches[0][1:1 + len(cpus)]
    if len(counts) != len(cpus) or not all(c.isdigit() for c in counts):
        raise ValueError("missing per-CPU watchdog count")
    return sum(map(int, counts))


def observe(seconds):
    node = Path("/proc/device-tree/watchdog@30c0000")
    irq = Path("/proc/interrupts")
    driver = Path("/sys/bus/platform/devices/30c0000.watchdog/driver").resolve(strict=True)
    if driver.name != "tegra_wdt_t18x":
        raise ValueError("unexpected watchdog driver")
    result = {
        "start_utc": datetime.now(timezone.utc).isoformat(),
        "driver": driver.name,
        "device_tree_timeout_s": int.from_bytes((node / "timeout-sec").read_bytes(), "big"),
        "expiry_count": int.from_bytes((node / "nvidia,expiry-count").read_bytes(), "big"),
        "poll_target_ms": 100,
        "initial_count": irq_total(irq.read_text()),
        "reset_tested": False,
    }
    last = result["initial_count"]
    changes = []
    start = previous = time.monotonic()
    largest_gap = 0.0
    while previous - start < seconds:
        time.sleep(0.1)
        count = irq_total(irq.read_text())
        now = time.monotonic()
        largest_gap = max(largest_gap, now - previous)
        previous = now
        if count < last:
            raise ValueError("IRQ counter fell during measurement")
        if count != last:
            changes.append({"elapsed_s": round(now - start, 4), "increment": count - last})
            last = count
    result.update(elapsed_s=round(previous - start, 4),
                  max_poll_gap_ms=round(largest_gap * 1000, 2), changes=changes)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=120)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 86400:
        parser.error("choose a duration between 1 and 86400 seconds")
    try:
        print(json.dumps(observe(args.seconds), indent=2))
    except (OSError, ValueError) as exc:
        parser.exit(1, "observation failed: %s\n" % exc)
