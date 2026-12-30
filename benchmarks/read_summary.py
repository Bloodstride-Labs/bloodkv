"""Summarize raw GET times, full-loop throughput and tick-based CPU usage."""

import json
import math
import sys
from pathlib import Path
from statistics import median


def report(path):
    data = json.loads(Path(path).read_text())
    print(path, "CPUs", data["cpus"], "spin us", data["spin_us"])
    for engine in data["versions"]:
        rounds = [r for r in data["rounds"] if r["engine"] == engine]
        assert rounds and all(len(r["ns"]) == data["samples"] for r in rounds)
        times = sorted(t for r in rounds for t in r["ns"])
        elapsed = sum(r["elapsed_ns"] for r in rounds)
        cores = sum(r["server_cpu_ns"] for r in rounds) / elapsed
        rates = [len(r["ns"]) * 1e9 / r["elapsed_ns"] for r in rounds]
        print(
            engine,
            f"{len(times)} GETs",
            "median/p95/p99 us",
            round(median(times) / 1000, 2),
            *(
                round(times[math.ceil(len(times) * q) - 1] / 1000, 2)
                for q in (0.95, 0.99)
            ),
            "live-lock reads",
            sum(r.get("local_checks", 0) for r in rounds),
            "ops/s",
            round(median(rates)),
            "cores",
            round(cores, 2),
            "server CPU us/GET",
            round(sum(r["server_cpu_ns"] for r in rounds) / len(times) / 1000, 2),
        )


if __name__ == "__main__":
    for filename in sys.argv[1:]:
        report(filename)
