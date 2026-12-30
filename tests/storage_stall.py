"""Delay a real sync on the last available follower. Never replay a client write."""

import argparse
import tempfile
import time
from pathlib import Path

import cluster
import redis
from quorum_recovery import caught, state


def check(g, call, delay, read_first=False, over_budget=False):
    for i in range(3):
        g.start(i)
    first = g.leader(timeout=35)
    oldterm = g.info(first)["raft_term"]
    p, unavailable = sorted(set(g.nodes) - {first})
    db = g.clients[first]
    assert db.set("counter", 0)
    assert db.set("payload", bytes(range(256)) * 512)
    sync = g.info(first)["commit_index"]
    for n in [p, unavailable]:
        caught(g, n, sync)
    g.kill(p)
    trace = g.home / "stall.trace"
    options = [
        "strace",
        "-D",
        "-q",
        "-T",
        "-o",
        str(trace),
        "-e",
        f"trace={call}",
        "-e",
        f"inject={call}:delay_enter={delay}ms:when=1",
    ]
    g.start(p, prefix=options)
    caught(g, p, sync)
    assert g.leader(timeout=20) == first
    g.kill(unavailable)
    # Let any traffic from the old link clear before the test write.
    time.sleep(0.65)
    assert g.info(first)["role"] == "master"
    assert f"{call}(" not in trace.read_text(), trace.read_text()
    count = 1 if call == "fdatasync" else 264
    slowest = 0
    for n in range(count):
        begin = time.monotonic()
        try:
            value = db.incr("counter")
            if read_first and n + 1 == 256 - sync:
                assert int(db.get("counter")) == n + 1
        except redis.RedisError as e:
            if over_budget:
                assert "outcome unknown" in str(e), e
                status = g.info(first)
                assert status["role"] != "master" and status["expired_acks"] > 0
                time.sleep(delay / 1000 + 0.1)
                assert "DELAYED" in trace.read_text()
                g.start(unavailable)
                replacement = g.leader(timeout=35)
                # The timed-out append might have reached durable storage.
                # Check before sending a different write, never replay it.
                c = g.clients[replacement]
                observed = int(c.get("counter"))
                assert observed in (0, 1)
                assert c.incrby("counter", 10) == observed + 10
                assert int(c.get("counter")) == observed + 10
                print(
                    "Expired acknowledgement refused, outcome reconciled, next command confirmed"
                )
                return
            time.sleep(delay / 1000 + 0.15)
            print(
                "Write",
                n + 1,
                "elapsed",
                round(time.monotonic() - begin, 3),
                type(e).__name__,
                str(e),
                trace.read_text()[:180],
                flush=True,
            )
            raise
        slowest = max(slowest, time.monotonic() - begin)
        assert value == n + 1
    assert not over_budget, "late acknowledgement incorrectly accepted"
    log = trace.read_text()
    assert any(
        call + "(" in row
        and float(row.rsplit("<", 1)[-1].rstrip(">")) >= delay / 1000 * 0.90
        for row in log.splitlines()
        if "<" in row
    ), log[:300]
    status = g.info(first)
    assert status["extended_ack_waits"] > 0, status
    assert status["raft_term"] == oldterm and status["role"] == "master"
    assert int(db.get("counter")) == count
    assert g.info(first)["local_read_checks"] == 0
    j = state(g, first)["last"]
    assert state(g, p)["last"] == j
    print(
        call,
        "read first" if read_first else "write first",
        delay,
        "ms, term",
        oldterm,
        "max write seconds",
        round(slowest, 3),
        "index",
        j,
        flush=True,
    )
    # Both disks must carry the acknowledged prefix even if the entire
    # live majority is killed immediately and the third voter is stale.
    g.kill(first)
    g.kill(p)
    for i in range(3):
        g.start(i)
    new = g.leader(timeout=35)
    assert g.clients[new].get("counter") == str(count).encode()
    assert g.clients[new].get("payload") == bytes(range(256)) * 512
    print("All values present after a complete restart", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", type=Path)
    ap.add_argument("--call", choices=["fsync", "fdatasync"])
    ap.add_argument("--delay", type=int, default=850)
    args = ap.parse_args()
    if args.engine:
        cluster.server = args.engine.resolve(strict=True)
    for op, read_first in (
        [(args.call, False)]
        if args.call
        else [("fdatasync", False), ("fsync", False), ("fsync", True)]
    ):
        with tempfile.TemporaryDirectory() as folder:
            group = cluster.Group(folder, server_args=("--peer-tcp",))
            try:
                check(group, op, args.delay, read_first)
            finally:
                group.close()

    if not args.call:
        with tempfile.TemporaryDirectory() as folder:
            group = cluster.Group(folder, server_args=("--peer-tcp",))
            try:
                check(group, "fdatasync", 2200, over_budget=True)
            finally:
                group.close()
