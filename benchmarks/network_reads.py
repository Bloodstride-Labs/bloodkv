"""One client and three distinct Linux network stacks per TLS cluster."""

import argparse
import ctypes
import hashlib
import json
import math
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

import redis

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from partition import eventually, inside, ip, shell, stop
from reads import load_target


class Network:
    def __init__(self, stack, number):
        self.hosts = []
        self.handles = []
        self.ports = [24000 + 3 * number + i for i in range(3)]
        outer_ns = os.readlink("/proc/self/ns/net")
        for i in range(3):
            host = f"192.0.2.{10 + number * 3 + i}"
            proc = subprocess.Popen(["unshare", "--net", "sleep", "3600"])
            stack.callback(stop, proc)
            eventually(
                lambda proc=proc: os.readlink(f"/proc/{proc.pid}/ns/net") != outer_ns
            )
            external = f"port{number}x{i}"
            inner = f"voter{number}x{i}"
            ip("link", "add", external, "type", "veth", "peer", "name", inner)
            ip("link", "set", inner, "netns", str(proc.pid))
            ip("link", "set", external, "master", "labbr")
            ip("link", "set", external, "up")
            for cmd in (
                ["link", "set", "lo", "up"],
                ["addr", "add", host + "/24", "dev", inner],
                ["link", "set", inner, "up"],
            ):
                shell(*inside(proc, "ip", *cmd))
            self.handles.append(proc)
            self.hosts.append(host)

    def command(self, index, args):
        return inside(self.handles[index], *args)

    def check(self, pids):
        actual = {os.readlink(f"/proc/{pid}/ns/net") for pid in pids}
        expected = {os.readlink(f"/proc/{p.pid}/ns/net") for p in self.handles}
        assert (
            len(actual) == 3
            and actual == expected
            and os.readlink("/proc/self/ns/net") not in actual
        )
        for p in self.handles:
            sockets = shell(*inside(p, "ss", "-Hnt"))
            assert "192.0.2." in sockets and "127.0.0.1" not in sockets
            assert "bloodkv-v1-" not in shell(*inside(p, "ss", "-Hx"))


def clock(pid):
    cid = ctypes.c_int()
    if ctypes.CDLL(None).clock_getcpuclockid(pid, ctypes.byref(cid)):
        raise RuntimeError("server CPU clock unavailable")
    return cid.value


def summarize(data):
    for depth in data["depths"]:
        for name in data["versions"]:
            rows = [
                r for r in data["runs"] if r["name"] == name and r["depth"] == depth
            ]
            ns = sorted(n for r in rows for n in r["times"])
            elapsed = sum(r["elapsed"] for r in rows)
            cpu = sum(r["cpu"] for r in rows)
            total = len(ns) * depth
            proof = sum(r["checks"] for r in rows)
            print(
                depth,
                name,
                "p50/p95/p99 us",
                *(
                    round(n / 1000, 2)
                    for n in [
                        statistics.median(ns),
                        ns[math.ceil(0.95 * len(ns)) - 1],
                        ns[math.ceil(0.99 * len(ns)) - 1],
                    ]
                ),
                "CPU us/key",
                round(cpu / total / 1000, 3),
                "cores",
                round(cpu / elapsed, 3),
                "GET/s",
                round(total * 1e9 / elapsed),
                "confirmations",
                proof,
                flush=True,
            )


def wire_reader(client, requests, expected):
    # Use the existing authenticated socket and standard RESP2. Each write
    # submits the entire pipeline. Verify every byte of every response.
    conn = client.connection_pool.get_connection("GET")
    try:
        sock = conn._sock
        import ssl

        assert (
            isinstance(sock, ssl.SSLSocket)
            and sock.context.verify_mode == ssl.CERT_REQUIRED
        )

        def bulk(value):
            return b"$%d\r\n" % len(value) + value + b"\r\n"

        calls = [
            b"".join(b"*2\r\n$3\r\nGET\r\n" + bulk(k.encode()) for k in keys)
            for keys in requests
        ]
        answers = [b"".join(bulk(v) for v in values) for values in expected]
        buf = bytearray(len(answers[0]))
        view = memoryview(buf)

        def read(i):
            at = 0
            t = time.perf_counter_ns()
            sock.sendall(calls[i])
            while at < len(buf):
                n = sock.recv_into(view[at:])
                if not n:
                    raise EOFError("short GET reply")
                at += n
            delta = time.perf_counter_ns() - t
            assert buf == answers[i]
            return delta

        return read, conn
    except BaseException:
        client.connection_pool.release(conn)
        raise


def measure(target, clocks, name, depth, count, r, wire):
    client, records, is_voter, _pids = target
    expected = [[records[(i + j) % 16][1] for j in range(depth)] for i in range(16)]
    requests = [[records[(i + j) % 16][0] for j in range(depth)] for i in range(16)]

    def read(i):
        keys = requests[i]
        if depth == 1:
            t = time.perf_counter_ns()
            response = client.execute_command("GET", keys[0])
            delta = time.perf_counter_ns() - t
            assert response == expected[i][0]
        else:
            batch = client.pipeline(transaction=False)
            for key in keys:
                batch.get(key)
            t = time.perf_counter_ns()
            response = batch.execute()
            delta = time.perf_counter_ns() - t
            assert response == expected[i]
        return delta

    if wire:
        read, conn = wire_reader(client, requests, expected)
    try:
        return timed(client, is_voter, read, clocks, name, depth, count, r)
    finally:
        if wire:
            client.connection_pool.release(conn)


def timed(client, is_voter, read, clocks, name, depth, count, r):
    for i in range(8):
        read(i)
    before = client.info("replication")
    ticks = [time.clock_gettime_ns(c) for c in clocks]
    start = time.perf_counter_ns()
    times = [read(i % 16) for i in range(count)]
    elapsed = time.perf_counter_ns() - start
    process_ns = [time.clock_gettime_ns(c) - n for c, n in zip(clocks, ticks)]
    cpu = sum(process_ns)
    after = client.info("replication")
    if is_voter:
        assert after["raft_term"] == before["raft_term"] and after["role"] == "master"
        assert after["local_read_checks"] == before["local_read_checks"] == 0
    checks = after.get("rpc_read_checks", 0) - before.get("rpc_read_checks", 0)
    if name == "BloodKV" or (name == "Previous" and depth == 1):
        assert count <= checks <= count * depth, (depth, checks, count)
        if depth == 1:
            assert checks == count and after["pipeline_gets"] == before["pipeline_gets"]
            assert after["pipeline_groups"] == before["pipeline_groups"]
            if name == "BloodKV":
                compact = after["compact_read_checks"] - before["compact_read_checks"]
                assert 0 < compact <= count
                assert after["probe_request_bytes"] > before["probe_request_bytes"]
    return {
        "name": name,
        "round": r,
        "depth": depth,
        "times": times,
        "elapsed": elapsed,
        "cpu": cpu,
        "process_ns": process_ns,
        "leader_id": before.get("leader_id", 0),
        "compact": after.get("compact_read_checks", 0)
        - before.get("compact_read_checks", 0),
        "probe_bytes": after.get("probe_request_bytes", 0)
        - before.get("probe_request_bytes", 0),
        "checks": checks,
        "grouped": after.get("pipeline_gets", 0) - before.get("pipeline_gets", 0),
    }


def run(a):
    if os.geteuid() != 0 or [i["ifname"] for i in json.loads(ip("-j", "link"))] != [
        "lo"
    ]:
        raise RuntimeError("use sudo unshare -n with only loopback in a disposable VM")
    if not __debug__:
        raise RuntimeError("assertions must be enabled")
    ip("link", "set", "lo", "up")
    ip("link", "add", "labbr", "type", "bridge")
    ip("addr", "add", "192.0.2.1/24", "dev", "labbr")
    ip("link", "set", "labbr", "up")
    pin = sorted(os.sched_getaffinity(0))[:4]
    assert len(pin) == 4
    data = {
        "kernel": platform.release(),
        "driver": redis.__version__,
        "wire": a.wire,
        "serial_only": a.depths == [1],
        "cpus": pin,
        "depths": a.depths,
        "rounds": a.rounds,
        "versions": {},
        "runs": [],
    }
    binaries = {
        "BloodKV": a.engine,
        "Redis": a.redis,
        "Valkey": a.valkey,
        "Previous": a.previous,
    }
    with ExitStack() as resources:
        targets = {}
        for index, (name, path) in enumerate(binaries.items()):
            voter = name in ("BloodKV", "Previous")
            path = Path(path).resolve(strict=True)
            network = Network(resources, index)
            home = resources.enter_context(tempfile.TemporaryDirectory())
            args = [path, "version" if voter else "--version"]
            version = subprocess.check_output(
                args, stderr=subprocess.STDOUT, text=True
            ).strip()
            data["versions"][name] = {
                "version": version,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "hosts": network.hosts,
            }
            print("Starting", name, version, flush=True)
            target = resources.enter_context(
                load_target(
                    home,
                    str(path),
                    voter,
                    None,
                    pin,
                    tcp=voter,
                    network=network,
                    serial=a.depths == [1],
                )
            )
            network.check(target[3])
            targets[name] = (target, [clock(p) for p in target[3]])
        os.sched_setaffinity(0, {pin[0]})
        names = list(binaries)
        for r in range(a.rounds):
            for depth in a.depths[r % len(a.depths) :] + a.depths[: r % len(a.depths)]:
                count = a.serial if depth == 1 else a.batches
                for n in [0, 1, 3, 2]:
                    name = names[(n + r) % 4]
                    data["runs"].append(
                        measure(*targets[name], name, depth, count, r, a.wire)
                    )
            print("Completed round", r + 1, flush=True)
    with open(a.out, "x") as f:
        json.dump(data, f, separators=(",", ":"))
        f.write("\n")
    summarize(data)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    for arg in ("engine", "redis", "valkey", "previous", "out"):
        cli.add_argument("--" + arg, required=True)
    cli.add_argument("--rounds", type=int, default=12)
    cli.add_argument("--serial", type=int, default=1024)
    cli.add_argument("--batches", type=int, default=96)
    cli.add_argument("--depths", type=int, nargs="+", default=[1, 64, 256])
    cli.add_argument("--wire", action="store_true")
    a = cli.parse_args()
    if (
        Path(a.out).exists()
        or min(a.rounds, a.serial, a.batches, *a.depths) < 1
        or max(a.depths) > 512
    ):
        cli.error("choose valid sizes and a new path")
    run(a)
