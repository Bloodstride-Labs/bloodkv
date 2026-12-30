"""Balanced execution orders for isolated, unpipelined GET comparisons."""

import argparse
import hashlib
import json
import os
import platform
import shutil
import tempfile
from itertools import permutations
from pathlib import Path
from statistics import median

from compare import bench, capture, choose_port

p = argparse.ArgumentParser()
p.add_argument("--binary", required=True)
p.add_argument("--baseline", required=True)
p.add_argument("--valkey", default="valkey-server")
p.add_argument("--out", required=True)
p.add_argument("--count", default=100160, type=int)
p.add_argument("--cycles", default=2, type=int)
a = p.parse_args()
if Path(a.out).exists() or a.count % 320 or a.count < 10000 or a.cycles < 1:
    p.error("choose a new file, positive cycles and a count divisible by 320")
cpus = sorted(os.sched_getaffinity(0))
assert len(cpus) >= 2
pair = [cpus[0], cpus[-1]]
targets = {
    "BloodKV": str(Path(a.binary).resolve()),
    "Baseline": str(Path(a.baseline).resolve()),
    "Valkey": shutil.which(a.valkey),
}
info = {
    "kernel": platform.release(),
    "cpus": pair,
    "Valkey": capture([targets["Valkey"], "--version"]),
    "client": capture(["redis-benchmark", "--version"]),
    "requests": a.count,
    "clients": 20,
    "pipeline": 1,
    "rounds": [],
}
for label in ("BloodKV", "Baseline"):
    info[label + " SHA256"] = hashlib.sha256(
        Path(targets[label]).read_bytes()
    ).hexdigest()
orders = list(permutations(targets))
for n in range(a.cycles):
    for order in orders if n % 2 == 0 else reversed(orders):
        row = {}
        for label in order:
            with tempfile.TemporaryDirectory(prefix="bkv-read-") as folder:
                result = bench(
                    "Valkey" if label == "Valkey" else "BloodKV",
                    targets[label],
                    choose_port(),
                    pair,
                    1,
                    a.count,
                    folder,
                    only_get=True,
                )
            row[label] = result["GET"]
        print({name: v["rps"] for name, v in row.items()}, flush=True)
        info["rounds"].append(row)
for engine in targets:
    print(
        engine,
        "median RPS and p95 ms",
        *[
            median(r[engine][m] for r in info["rounds"])
            for m in ("rps", "p95_latency_ms")
        ],
    )
with open(a.out, "x") as f:
    json.dump(info, f, indent=2)
    f.write("\n")
