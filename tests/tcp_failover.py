"""Exercise TCP pipelines through failover and a coordinated offline credential change."""

import concurrent.futures
import json
import os
import secrets
import signal
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path

import redis
from cluster import Group
from tls import client, keys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from network_reads import Network, ip


def rotate(g):
    for i in list(g.nodes):
        g.kill(i)
    old = g.secret
    ca = g.home / "old"
    ca.mkdir()
    (ca / "localhost.crt").write_bytes((g.home / "localhost.crt").read_bytes())
    g.secret = keys(g.home, g.network.hosts)
    g.peer.write_text(secrets.token_hex(32))
    for i in range(3):
        g.clients[i].close()
        g.clients[i] = client(g.home, g.ports[i], g.secret, host=g.network.hosts[i])
        g.start(i)
    leader = g.leader(timeout=30)
    for home, secret, marker in [
        (ca, g.secret, "CERTIFICATE_VERIFY_FAILED"),
        (g.home, old, "WRONGPASS"),
    ]:
        db = client(home, g.ports[leader], secret, host=g.network.hosts[leader])
        try:
            db.get("orders")
        except redis.RedisError as err:
            assert marker in str(err).upper(), err
        else:
            raise AssertionError("retired credentials were accepted")
        finally:
            db.close()
    return leader


def exercise(g, epochs):
    for i in range(3):
        g.start(i)
    leader = g.leader(timeout=30)
    g.network.check([p.pid for p in g.nodes.values()])
    assert g.clients[leader].mset({"orders": 0, "receipt": 0})
    guard = threading.Lock()
    finished = threading.Event()
    ack = 0

    def reader(i):
        c = client(g.home, g.ports[i], g.secret, host=g.network.hosts[i])
        last = reads = misses = 0
        try:
            while not finished.is_set():
                with guard:
                    floor = ack
                try:
                    with c.pipeline(transaction=False) as p:
                        for _ in range(32):
                            p.get("orders").get("receipt")
                        result = p.execute()
                except (redis.ConnectionError, redis.TimeoutError):
                    misses += 1
                    finished.wait(0.05)
                    continue
                except redis.ResponseError as err:
                    assert any(
                        x in str(err).upper()
                        for x in ("MOVED", "CLUSTERDOWN", "ELECTION", "MAJORITY")
                    ), err
                    misses += 1
                    finished.wait(0.05)
                    continue
                assert len(result) == 64
                for pair in result:
                    v = int(pair)
                    assert v >= max(last, floor), (i, v, last, floor)
                    last = v
                    reads += 1
                finished.wait(0.002)
        finally:
            c.close()
        return reads, misses

    def publish(n):
        nonlocal ack
        for _ in range(32):
            v = ack + 1
            assert g.clients[n].mset({"orders": v, "receipt": v})
            with guard:
                ack = v
            time.sleep(0.01)

    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        jobs = [pool.submit(reader, i) for i in range(3)]
        try:
            for phase in range(epochs):
                publish(leader)
                old = leader
                g.nodes[old].send_signal(signal.SIGSTOP)
                try:
                    leader = g.leader(timeout=40, ignore=(old,))
                    assert (
                        g.clients[leader].mget(["orders", "receipt"])
                        == [str(ack).encode()] * 2
                    )
                    publish(leader)
                finally:
                    g.nodes[old].send_signal(signal.SIGCONT)
                leader = g.leader(timeout=40)
                assert all(g.info(i)["local_read_checks"] == 0 for i in range(3))
                print(
                    "Completed election",
                    phase + 1,
                    "acknowledged pairs",
                    ack,
                    flush=True,
                )
                for job in jobs:
                    if job.done():
                        job.result()
        finally:
            finished.set()
        results = [job.result() for job in jobs]
    print(
        "Verified GET replies",
        sum(n for n, _ in results),
        "rejected or interrupted batches",
        sum(m for _, m in results),
        flush=True,
    )
    assert sum(n for n, _ in results) > 0
    leader = rotate(g)
    assert g.clients[leader].mget(["orders", "receipt"]) == [str(ack).encode()] * 2
    publish(leader)
    assert g.clients[leader].mget(["orders", "receipt"]) == [str(ack).encode()] * 2
    print(
        "Offline credential change, revoked certificate and password rejection, and retained pairs passed"
    )


if __name__ == "__main__":
    if (
        not __debug__
        or os.geteuid() != 0
        or [i["ifname"] for i in json.loads(ip("-j", "link"))] != ["lo"]
    ):
        raise RuntimeError("use sudo unshare -n on a disposable VM")
    ip("link", "set", "lo", "up")
    ip("link", "add", "labbr", "type", "bridge")
    ip("addr", "add", "192.0.2.1/24", "dev", "labbr")
    ip("link", "set", "labbr", "up")
    with tempfile.TemporaryDirectory() as root, ExitStack() as cleanup:
        group = Group(root, network=Network(cleanup, 0), server_args=("--peer-tcp",))
        cleanup.callback(group.close)
        exercise(group, 4)
