"""Low traffic sanity check for default, blocking and fixed polling."""

import argparse
import json
import os
import tempfile
import time
from pathlib import Path

from durable import voters
from reads import cpu_ticks


def exercise(engine, duration, flags):
    with (
        tempfile.TemporaryDirectory() as folder,
        voters(folder, engine, server_args=flags) as (db, _, group),
    ):
        pids = [p.pid for p in group.nodes.values()]
        assert db.set("row", b"cold")
        for _ in range(50):
            assert db.get("row") == b"cold"
        readings = {}
        for kind in ("idle", "sparse"):
            ticks = cpu_ticks(pids)
            start = time.monotonic()
            count = 0
            while time.monotonic() - start < duration:
                if kind == "sparse":
                    assert db.get("row") == b"cold"
                    count += 1
                time.sleep(0.01)
            elapsed = time.monotonic() - start
            used = (cpu_ticks(pids) - ticks) / os.sysconf("SC_CLK_TCK")
            readings[kind] = {
                "seconds": elapsed,
                "reads": count,
                "cpu_seconds": used,
                "cores": used / elapsed,
            }
        assert all(p.poll() is None for p in group.nodes.values())
        return readings


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--seconds", type=int, default=10)
    ap.add_argument("--out", required=True)
    options = ap.parse_args()
    if options.seconds < 5 or Path(options.out).exists():
        ap.error("use at least five seconds and a fresh output path")
    data = {}
    for name, flags in [
        ("default", ()),
        ("blocking", ("--read-spin-us", "0")),
        ("fixed", ("--read-spin-us", "400")),
    ]:
        data[name] = exercise(options.engine, options.seconds, flags)
        print(name, data[name], flush=True)
    with open(options.out, "x") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
