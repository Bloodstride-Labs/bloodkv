"""Assert a completed monotone write is never followed by a stale read during leader replacement."""

import argparse
import concurrent.futures
import os
import signal
import tempfile
import threading
import time

import redis
from cluster import Group
from tls import client


def verify(g, epochs, tcp=False):
    for i in range(3):
        g.start(i)
    leader = g.leader(timeout=30)
    key = "inventory:watermark"
    assert g.clients[leader].set(key, 0)
    ack = 0
    gate = threading.Lock()
    stop = threading.Event()

    def observe(i):
        db = client(g.home, g.ports[i], g.secret)
        count = 0
        rejected = 0
        seen = 0
        try:
            while not stop.is_set():
                with gate:
                    floor = ack
                try:
                    result = db.get(key)
                except (redis.ConnectionError, redis.TimeoutError):
                    rejected += 1
                    stop.wait(0.03)
                    continue
                except redis.ResponseError as exc:
                    assert any(
                        t in str(exc).upper()
                        for t in ("MOVED", "CLUSTERDOWN", "MAJORITY", "ELECTION")
                    ), exc
                    rejected += 1
                    stop.wait(0.025)
                    continue
                assert result is not None and int(result) >= max(seen, floor), (
                    i,
                    result,
                    seen,
                    floor,
                )
                seen = int(result)
                count += 1
            return count, rejected
        finally:
            db.close()

    def publish(i):
        nonlocal ack
        for _ in range(30):
            next_value = ack + 1
            assert g.clients[i].set(key, next_value)
            with gate:
                ack = next_value
            time.sleep(0.01)

    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        readers = [pool.submit(observe, n) for n in range(3)]
        try:
            for epoch in range(epochs):
                publish(leader)
                old = leader
                g.nodes[old].send_signal(signal.SIGSTOP)
                try:
                    leader = g.leader(timeout=40, ignore=(old,))
                    assert int(g.clients[leader].get(key)) == ack
                    publish(leader)
                finally:
                    g.nodes[old].send_signal(signal.SIGCONT)
                leader = g.leader(timeout=40)
                assert int(g.clients[leader].get(key)) == ack
                if tcp:
                    for _ in range(12):
                        assert int(g.clients[leader].get(key)) == ack
                    status = g.info(leader)
                    assert status["local_read_checks"] == 0
                    assert status["compact_read_checks"] > 0
                    assert status["pipeline_gets"] == 0
                else:
                    assert g.info(leader)["local_read_checks"] > 0
                print(
                    "phase",
                    epoch + 1,
                    "confirmed",
                    ack,
                    "new leader",
                    leader + 1,
                    flush=True,
                )
                for task in readers:
                    if task.done():
                        task.result()
        finally:
            stop.set()
        stats = [task.result() for task in readers]
    for i in range(3):
        g.kill(i)
    for i in range(3):
        g.start(i)
    assert int(g.clients[g.leader(timeout=30)].get(key)) == ack
    print(
        "Continuous readers:",
        stats,
        "accepted",
        sum(n for n, _ in stats),
        "writes",
        ack,
        "all observations at or above their start watermark",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--peer-tcp", action="store_true")
    opts = parser.parse_args()
    cycles = int(os.getenv("EPOCHS", "4"))
    if not 1 <= cycles <= 30:
        raise ValueError("use one to thirty epochs")
    with tempfile.TemporaryDirectory() as home:
        group = Group(home, server_args=("--peer-tcp",) if opts.peer_tcp else ())
        try:
            verify(group, cycles, opts.peer_tcp)
        finally:
            group.close()
