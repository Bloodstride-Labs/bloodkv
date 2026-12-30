"""Verify and summarize individual GET samples, never per-batch averages."""

import json
import math
import statistics
import sys
from collections import Counter
from pathlib import Path


def stats(rows):
    times = sorted(n for row in rows for n in row["times"])
    elapsed = sum(r["elapsed"] for r in rows)
    cpu = sum(r["cpu"] for r in rows)
    return [
        statistics.median(times) / 1e3,
        times[math.ceil(len(times) * 0.95) - 1] / 1e3,
        times[math.ceil(len(times) * 0.99) - 1] / 1e3,
        cpu / len(times) / 1e3,
        cpu / elapsed,
        len(times) * 1e9 / elapsed,
    ]


def verify(path):
    data = json.loads(Path(path).read_text())
    versions = data["versions"]
    assert data["serial_only"] and data["depths"] == [1]
    assert len(set(data["cpus"])) == 4
    assert data["rounds"] % 4 == 0 and len(versions) == 4
    hosts = [ip for v in versions.values() for ip in v["hosts"]]
    assert len(set(hosts)) == 12 and all(ip.startswith("192.0.2.") for ip in hosts)
    grouped = {k: [] for k in versions}
    order = Counter()
    for r in range(data["rounds"]):
        block = [row for row in data["runs"] if row["round"] == r]
        assert len(block) == 4 and {v["name"] for v in block} == set(versions)
        for i, row in enumerate(block):
            key = row["name"]
            assert row["depth"] == 1 and row["grouped"] == 0 and row["cpu"] > 0
            assert min(row["times"]) > 0 and row["elapsed"] >= sum(row["times"])
            if key in ("BloodKV", "Previous"):
                assert row["checks"] == len(row["times"])
            if i:
                order[block[i - 1]["name"], key] += 1
            grouped[key].append(row)
    assert len(order) == 12 and set(order.values()) == {data["rounds"] // 4}
    assert len({len(row["times"]) for row in data["runs"]}) == 1
    assert len(data["runs"]) == 4 * data["rounds"]
    return data, grouped


def report(path):
    data, grouped = verify(path)
    labels = {
        "BloodKV": data["versions"]["BloodKV"]["version"].split()[-1],
        "Redis": "8.12.2",
        "Valkey": "9.2.2",
        "Previous": data["versions"]["Previous"]["version"].split()[-1],
    }
    lines = [
        "| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for k, rows in grouped.items():
        label = ("BloodKV" if k == "Previous" else k) + " " + labels[k]
        assert labels[k] in data["versions"][k]["version"]
        values = stats(rows)
        vals = [
            f"{v:,.0f}" if i == 5 else f"{v:,.2f}" if i < 4 else f"{v:.3f}"
            for i, v in enumerate(values)
        ]
        lines.append("| " + label + " | " + " | ".join(vals) + " |")
    return "\n".join(lines)


if __name__ == "__main__":
    for name in sys.argv[1:]:
        print(name)
        print(report(name))
