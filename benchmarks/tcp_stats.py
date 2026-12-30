"""Check the run structure and recompute TCP latency and CPU tables."""

import argparse
import collections
import json
import math
import statistics
from pathlib import Path


def stats(rows):
    times = sorted(x for r in rows for x in r["times"])
    per_batch = rows[0]["depth"]
    total = len(times) * per_batch
    cpu = sum(r["cpu"] for r in rows)
    duration = sum(r["elapsed"] for r in rows)
    return {
        "median": statistics.median(times) / 1e3,
        "p95": times[math.ceil(len(times) * 0.95) - 1] / 1e3,
        "p99": times[math.ceil(len(times) * 0.99) - 1] / 1e3,
        "cpu": cpu / total / 1000,
        "cores": cpu / duration,
        "rate": total * 1e9 / duration,
        "checks": sum(r["checks"] for r in rows),
        "grouped": sum(r["grouped"] for r in rows),
        "samples": len(times),
        "total": total,
    }


def summarize(path):
    obj = json.loads(Path(path).read_text())
    rounds = obj["rounds"]
    names = list(obj["versions"])
    assert names == ["BloodKV", "Redis", "Valkey", "Previous"]
    assert len(obj["cpus"]) == 4 and len(set(obj["cpus"])) == 4
    hosts = [h for v in obj["versions"].values() for h in v["hosts"]]
    assert len(set(hosts)) == 12 and all(h.startswith("192.0.2.") for h in hosts)
    assert (
        len(obj["runs"]) == len(names) * len(obj["depths"]) * rounds and rounds % 4 == 0
    )
    results = {}
    for d in obj["depths"]:
        records = [row for row in obj["runs"] if row["depth"] == d]
        order = collections.Counter()
        for r in range(rounds):
            block = [x["name"] for x in records if x["round"] == r]
            assert len(set(block)) == len(names) == len(block)
            for i in range(1, len(block)):
                order[block[i - 1], block[i]] += 1
        assert len(order) == 12 and set(order.values()) == {rounds // 4}
        assert len({len(r["times"]) for r in records}) == 1
        assert all(
            r["cpu"] > 0 and r["elapsed"] >= sum(r["times"]) and min(r["times"]) > 0
            for r in records
        )
        by = {n: [r for r in records if r["name"] == n] for n in names}
        assert all(
            len(r["times"]) <= r["checks"] <= len(r["times"]) * d for r in by["BloodKV"]
        )
        results[d] = {n: stats(rows) for n, rows in by.items()}
    return obj, results


def table(path):
    _obj, results = summarize(path)
    lines = [
        "| GETs per call | Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |",
        "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    labels = {
        "BloodKV": "BloodKV 0.9.0",
        "Redis": "Redis 8.12.2",
        "Valkey": "Valkey 9.2.2",
        "Previous": "BloodKV 0.8.0",
    }
    for depth, rows in results.items():
        for name, r in rows.items():
            lines.append(
                f"| {depth} | {labels[name]} | {r['median']:,.2f} | {r['p95']:,.2f} | {r['p99']:,.2f} | {r['cpu']:,.3f} | {r['cores']:.3f} | {r['rate']:,.0f} |"
            )
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+")
    for p in parser.parse_args().paths:
        print(p)
        print(table(p))
