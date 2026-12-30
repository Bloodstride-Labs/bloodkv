"""Single-shard comparison. Use an isolated Linux VM and empty network namespace.
Time one logical operation per request. Check local + at least one replica fsync.
"""

import argparse
import hashlib
import itertools
import json
import math
import platform
import random
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from statistics import median

import redis

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import cluster
from tls import client, keys


def eventually(fn, timeout=40):
    until = time.monotonic() + timeout
    last = None
    while time.monotonic() < until:
        try:
            if fn():
                return
        except (redis.ConnectionError, redis.ResponseError, redis.TimeoutError) as e:
            last = e
        time.sleep(0.1)
    raise TimeoutError(str(last) if last else "cluster setup or convergence")


def endpoints():
    with ExitStack() as cleanup:
        ports = []
        while len(ports) < 3:
            p = random.randint(22000, 30000)
            try:
                for q in (p, p + 10000):
                    s = cleanup.enter_context(socket.socket())
                    s.bind(("127.0.0.1", q))
            except OSError:
                continue
            ports.append(p)
        return ports


def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(8)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def visible_servers(home, secret, ports):
    return [client(home, p, secret) for p in ports]


@contextmanager
def reference(home, binary, *, network=None):
    home = Path(home)
    hosts = network.hosts if network else ["127.0.0.1"] * 3
    secret = keys(home, hosts if network else ())
    ports = network.ports if network else endpoints()
    clients = (
        [client(home, p, secret, host=h) for p, h in zip(ports, hosts)]
        if network
        else visible_servers(home, secret, ports)
    )
    with ExitStack() as cleanup:
        for i, (p, c) in enumerate(zip(ports, clients)):
            path = home / f"node-{i}"
            path.mkdir(mode=0o700)
            config = path / "server.conf"
            config.write_text(f"""bind {hosts[i]}
port 0
tls-port {p}
tls-cert-file {home}/localhost.crt
tls-key-file {home}/localhost.key
tls-ca-cert-file {home}/localhost.crt
tls-auth-clients no
tls-replication yes
tls-cluster yes
requirepass {secret}
masterauth {secret}
cluster-enabled yes
cluster-config-file cluster.conf
cluster-announce-ip {hosts[i]}
cluster-node-timeout 5000
appendonly yes
appendfsync always
repl-diskless-sync-delay 0
save ""
loglevel warning
""")
            config.chmod(0o600)
            proc = subprocess.Popen(
                network.command(i, [binary, str(config)])
                if network
                else [binary, str(config)],
                cwd=path,
                stdout=subprocess.DEVNULL,
            )
            cleanup.callback(stop, proc)
            cleanup.callback(c.close)
            eventually(c.ping, 8)
        primary = clients[0]

        def command(c, *parts):
            return c.execute_command("CLUSTER", *parts)

        command(primary, "ADDSLOTSRANGE", 0, 16383)
        owner = command(primary, "MYID")
        for other, host in zip(ports[1:], hosts[1:]):
            command(primary, "MEET", host, other)

        def joined():
            return all(b"cluster_known_nodes:3" in command(c, "INFO") for c in clients)

        eventually(joined)
        for follower in clients[1:]:
            command(follower, "REPLICATE", owner)
        eventually(
            lambda: (
                primary.info("replication")["connected_slaves"] == 2
                and all(
                    c.info("replication")["master_link_status"] == "up"
                    for c in clients[1:]
                )
                and all(b"cluster_state:ok" in command(c, "INFO") for c in clients)
            )
        )
        for c in clients:
            assert c.config_get("appendfsync")["appendfsync"] == "always"
            assert c.info("persistence")["aof_enabled"] == 1
        yield primary, clients[1:], None


@contextmanager
def voters(home, binary, *, server_args=(), network=None):
    cluster.server = Path(binary).resolve()
    group = cluster.Group(home, server_args=server_args, network=network)
    try:
        for n in range(3):
            group.start(n)
        idx = group.leader(timeout=25)
        yield (
            group.clients[idx],
            [group.clients[n] for n in range(3) if n != idx],
            group,
        )
    finally:
        group.close()


def checked(c, cmd, ref):
    if ref and cmd[0] != "GET":
        tx = c.pipeline(transaction=False)
        tx.execute_command(*cmd)
        tx.execute_command("WAIT", 1, 5000)
        tx.execute_command("WAITAOF", 1, 1, 5000)
        value, received, acks = tx.execute()
        if received < 1 or acks[0] != 1 or acks[1] < 1:
            raise AssertionError(("missing durable copies", acks))
        return value
    return c.execute_command(*cmd)


def measure(c, followers, group, count, parallel):
    ref = group is None
    result = {}
    marker = "{durable}"
    value = bytes(range(256)) * 4
    updates = [(f"{marker}item{n}", bytes([n]) * 256) for n in range(8)]
    batch = ("MSET", *itertools.chain.from_iterable(updates))

    def key(i):
        return f"{marker}record{i}"

    for i in range(16):
        assert checked(c, ("SET", key(i), value), ref)
    jobs = ["SET", "INCR", "MSET", "GET"]
    for task in jobs:

        def step(i, task=task):
            if task == "SET":
                cmd = ("SET", key(i % 16), i.to_bytes(8, "little") + value[8:])
            elif task == "GET":
                cmd = ("GET", key(i % 16))
            elif task == "INCR":
                cmd = ("INCR", marker + "count")
            else:
                cmd = batch
            begin = time.perf_counter_ns()
            actual = checked(c, cmd, ref)
            ms = (time.perf_counter_ns() - begin) / 1e6
            if task == "GET":
                assert len(actual) == 1024 and actual[8:] == value[8:]
            elif task == "INCR":
                assert isinstance(actual, int) and actual >= 1
            else:
                assert actual is True or actual == b"OK", actual
            return ms

        with ThreadPoolExecutor(max_workers=parallel) as pool:
            list(pool.map(step, range(8)))
            start = time.perf_counter_ns()
            latencies = list(pool.map(step, range(count)))
            duration = (time.perf_counter_ns() - start) / 1e9
        item = {"ms": latencies, "throughput": count / duration}
        result[task] = item
        print(
            task,
            "median/p95",
            round(median(latencies), 3),
            round(sorted(latencies)[math.ceil(0.95 * count) - 1], 3),
            "ops/s",
            round(item["throughput"], 1),
            flush=True,
        )
    assert int(c.get(marker + "count")) == count + 8
    assert c.mget([name for name, _ in updates]) == [data for _, data in updates]
    if ref:
        for f in followers:
            f.execute_command("READONLY")
            eventually(lambda f=f: int(f.get(marker + "count") or 0) == count + 8)
            assert f.mget([name for name, _ in updates]) == [
                data for _, data in updates
            ]
    else:
        index = c.info("replication")["commit_index"]
        eventually(
            lambda: all(
                f.info("replication")["commit_index"] >= index for f in followers
            )
        )
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", required=True)
    parser.add_argument("--redis", required=True)
    parser.add_argument("--valkey", required=True)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--count", type=int, default=128)
    parser.add_argument("--parallel", type=int, default=1)
    parser.add_argument("--out", required=True)
    a = parser.parse_args()
    if a.rounds < 1 or a.count < 8 or not 1 <= a.parallel <= 16 or Path(a.out).exists():
        parser.error("choose fresh output and valid sizes")
    programs = {
        k: str(Path(path).resolve())
        for k, path in [("BloodKV", a.engine), ("Redis", a.redis), ("Valkey", a.valkey)]
    }
    report = {
        "kernel": platform.release(),
        "client": redis.__version__,
        "parallel": a.parallel,
        "samples": a.count,
        "versions": {},
        "rounds": [],
    }
    for name, exe in programs.items():
        version = subprocess.check_output(
            [exe, "version" if name == "BloodKV" else "--version"],
            stderr=subprocess.STDOUT,
            text=True,
        ).strip()
        report["versions"][name] = {
            "version": version,
            "sha256": hashlib.sha256(Path(exe).read_bytes()).hexdigest(),
        }
    print(report["versions"], flush=True)
    names = list(programs)
    for i in range(a.rounds):
        order = names[i % 3 :] + names[: i % 3]
        if i % 6 >= 3:
            order.reverse()
        for name in order:
            print("round", i + 1, name, flush=True)
            service = voters if name == "BloodKV" else reference
            with (
                tempfile.TemporaryDirectory(prefix="sync-test-") as home,
                service(home, programs[name]) as (c, peers, g),
            ):
                result = measure(c, peers, g, a.count, a.parallel)
                report["rounds"].append(
                    {"round": i + 1, "engine": name, "results": result}
                )
    with open(a.out, "x") as f:
        json.dump(report, f, indent=1)
        f.write("\n")


if __name__ == "__main__":
    main()
