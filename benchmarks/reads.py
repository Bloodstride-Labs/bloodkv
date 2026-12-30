"""Verified single-connection reads after replicated, durable writes."""

import argparse
import hashlib
import itertools
import json
import math
import os
import platform
import subprocess
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from statistics import median

import redis
from durable import checked, eventually, reference, voters


def cpu_ticks(pids):
    return sum(
        sum(
            map(
                int,
                Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[11:13],
            )
        )
        for pid in pids
    )


@contextmanager
def load_target(
    home, program, is_voter, spin, pin, tcp=False, network=None, serial=False
):
    launch = voters if is_voter else reference
    options = (
        {"server_args": ("--read-spin-us", str(spin))}
        if spin is not None and is_voter
        else {}
    )
    if tcp:
        options["server_args"] = ("--peer-tcp", *options.get("server_args", ()))
    with launch(home, program, network=network, **options) as (
        primary,
        followers,
        group,
    ):
        if is_voter:
            pids = [
                group.nodes[c.info("replication")["cluster_node"] - 1].pid
                for c in [primary, *followers]
            ]
        else:
            pids = [c.info("server")["process_id"] for c in [primary, *followers]]
        assert len(set(pids)) == 3
        if pin:
            for pid, cpu in zip(pids, pin[1:]):
                # Apply the same affinity to every thread of each server.
                for task in Path(f"/proc/{pid}/task").iterdir():
                    os.sched_setaffinity(int(task.name), {cpu})
        rows = [
            (
                f"{{durable}}record{i}",
                bytes([i]) + bytes(range(256))[1:] + bytes(range(256)) * 3,
            )
            for i in range(16)
        ]
        for k, v in rows:
            if serial:
                # Setup is sequential too. No client pipeline is used.
                with primary.client() as seed:
                    assert seed.set(k, v)
                    if not is_voter:
                        assert seed.execute_command("WAIT", 1, 5000) >= 1
                        local, remote = seed.execute_command("WAITAOF", 1, 1, 5000)
                        assert local == 1 and remote >= 1
            else:
                assert checked(primary, ("SET", k, v), not is_voter)
        if is_voter:
            index = primary.info("replication")["commit_index"]
            eventually(
                lambda: all(
                    c.info("replication")["commit_index"] >= index for c in followers
                )
            )
        else:
            for c in followers:
                c.execute_command("READONLY")
                for k, v in rows:
                    assert c.get(k) == v
        yield primary, rows, is_voter, pids


def sample(target, count, pin):
    primary, rows, is_voter, pids = target
    # Each sample includes the client library and a verified TLS round trip.
    for k, v in rows:
        assert checked(primary, ("GET", k), not is_voter) == v
    if pin:
        os.sched_setaffinity(0, {pin[0]})
    confirmed = (
        primary.info("replication").get("local_read_checks", 0) if is_voter else 0
    )
    ticks = cpu_ticks(pids)
    times = []
    start = time.perf_counter_ns()
    for i in range(count):
        k, expected = rows[i % len(rows)]
        cmd = ("GET", k)
        begin = time.perf_counter_ns()
        actual = checked(primary, cmd, not is_voter)
        end = time.perf_counter_ns()
        assert actual == expected, k
        times.append(end - begin)
    elapsed = time.perf_counter_ns() - start
    used_ns = (cpu_ticks(pids) - ticks) * 10**9 // os.sysconf("SC_CLK_TCK")
    print(
        "median/p95 us",
        round(median(times) / 1e3, 1),
        round(sorted(times)[math.ceil(0.95 * count) - 1] / 1e3, 1),
        "ops/s",
        round(count * 1e9 / elapsed),
        flush=True,
    )
    checks = (
        primary.info("replication").get("local_read_checks", 0) - confirmed
        if is_voter
        else 0
    )
    return {
        "ns": times,
        "elapsed_ns": elapsed,
        "server_cpu_ns": used_ns,
        "local_checks": checks,
    }


def main():
    ap = argparse.ArgumentParser()
    for n in ("engine", "redis", "valkey", "out"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--rounds", type=int, default=6)
    ap.add_argument("--count", type=int, default=2048)
    ap.add_argument("--spin-us", type=int)
    ap.add_argument(
        "--previous",
        help="compare the 0.6.0 executable in default and fixed 400 us modes",
    )
    ap.add_argument(
        "--transport-control",
        action="store_true",
        help="include the current TCP-only binary as a fifth engine instead of the previous 400 us setting",
    )
    ap.add_argument("--pin", action="store_true")
    ap.add_argument(
        "--interleave",
        action="store_true",
        help="keep all clusters open between rounds to reduce host drift",
    )
    args = ap.parse_args()
    original = os.sched_getaffinity(0)
    pin = sorted(original)[:4] if args.pin else []
    if args.pin and len(pin) != 4:
        ap.error("need four allowed CPUs for --pin")
    if args.count < 16 or args.rounds < 1 or Path(args.out).exists():
        ap.error("use fresh output and positive sizes")
    binaries = {"BloodKV": args.engine, "Redis": args.redis, "Valkey": args.valkey}
    if args.transport_control and not args.previous:
        ap.error("--transport-control requires --previous")
    if args.previous:
        if args.spin_us is not None or args.rounds % 10:
            ap.error(
                "--previous requires default settings and a multiple of ten rounds"
            )
        binaries["BloodKV previous"] = args.previous
        if args.transport_control:
            binaries["BloodKV TCP"] = args.engine
        else:
            binaries["BloodKV previous 400"] = args.previous
    data = {
        "versions": {},
        "rounds": [],
        "client": redis.__version__,
        "kernel": platform.release(),
        "samples": args.count,
        "cpus": pin,
        "spin_us": args.spin_us,
        "interleaved": args.interleave,
    }
    for name, binary in binaries.items():
        binary = Path(binary).resolve()
        binaries[name] = str(binary)
        version = subprocess.check_output(
            [binary, "version" if name.startswith("BloodKV") else "--version"],
            text=True,
            stderr=subprocess.STDOUT,
        ).strip()
        data["versions"][name] = {
            "version": version,
            "sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        }
    if args.previous:
        # Balanced five-way crossover. Each configuration occupies each
        # position twice, with every other configuration preceding it twice.
        names = list(binaries)
        orders = [[names[(n + i) % 5] for n in [0, 1, 4, 2, 3]] for i in range(5)]
        orders += [order[::-1] for order in orders]
    else:
        orders = list(itertools.permutations(binaries))

    def prepare(name, resources):
        home = resources.enter_context(tempfile.TemporaryDirectory())
        return resources.enter_context(
            load_target(
                home,
                binaries[name],
                name.startswith("BloodKV"),
                400 if name == "BloodKV previous 400" else args.spin_us,
                pin,
                tcp=name == "BloodKV TCP",
            )
        )

    with ExitStack() as persistent:
        live = {}
        if args.interleave:
            for name in binaries:
                live[name] = prepare(name, persistent)
        for r in range(args.rounds):
            for name in orders[r % len(orders)]:
                print(r + 1, name, flush=True)
                with ExitStack() as single:
                    target = live[name] if live else prepare(name, single)
                    try:
                        metrics = sample(target, args.count, pin)
                    finally:
                        os.sched_setaffinity(0, original)
                if args.transport_control:
                    if name == "BloodKV" and metrics["local_checks"] == 0:
                        raise RuntimeError("no local lock confirmations on this host")
                    if name == "BloodKV TCP" and metrics["local_checks"]:
                        raise RuntimeError(
                            "unexpected local confirmation in TCP control"
                        )
                data["rounds"].append(dict(round=r + 1, engine=name, **metrics))
    with open(args.out, "x") as f:
        json.dump(data, f, separators=(",", ":"))
        f.write("\n")


if __name__ == "__main__":
    main()
