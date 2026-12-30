"""Verify a complete counter history against the real-time order of operations.

Each successful INCR has a unique position in the sequential history. A GET of
n must be after increment n and before increment n+1. Equal reads commute.
Only kill a leader between complete batches so there are no unknown writes.
"""

import argparse
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from cluster import Group
from tls import client


def validate(history):
    increments = sorted(v for _, _, write, v in history if write)
    assert increments == list(range(1, len(increments) + 1)), (
        "lost or duplicate increment"
    )
    events = []
    for begin, end, write, value in history:
        assert begin <= end and 0 <= value <= len(increments)
        # Consecutive reads returning the same value have the same rank.
        rank = 2 * value + int(not write)
        events.append((begin, False, rank))
        events.append((end, True, rank))
    latest = 0
    for at, finished, rank in sorted(events):
        if finished:
            latest = max(latest, rank)
        else:
            assert latest <= rank, ("real-time order violated", at, latest, rank)


def run(g, rounds, count):
    for i in range(3):
        g.start(i)
    log = []
    key = b"stock:allocated"
    leader = g.leader(timeout=30)
    assert g.clients[leader].set(key, 0)
    for phase in range(rounds):
        start = Barrier(6, timeout=15)

        def worker(i, leader=leader, start=start):
            db = client(g.home, g.ports[leader], g.secret)
            records = []
            write = i < 2
            try:
                assert db.ping()
                start.wait()
                for _ in range(count if write else count * 3):
                    begin = time.monotonic_ns()
                    result = db.incr(key) if write else db.get(key)
                    end = time.monotonic_ns()
                    records.append((begin, end, write, int(result)))
            finally:
                db.close()
            return records

        with ThreadPoolExecutor(max_workers=6) as pool:
            for records in pool.map(worker, range(6)):
                log.extend(records)
        validate(log)
        expected = str(2 * (phase + 1) * count).encode()
        assert g.clients[leader].get(key) == expected
        old = leader
        g.kill(old)
        leader = g.leader(timeout=30)
        assert g.clients[leader].get(key) == expected
        g.start(old)
        leader = g.leader(timeout=30)
        print(
            "phase",
            phase + 1,
            "operations",
            len(log),
            "latest count",
            expected.decode(),
            flush=True,
        )
    for i in list(g.nodes):
        g.kill(i)
    for i in range(3):
        g.start(i)
    assert g.clients[g.leader(timeout=30)].get(key) == expected
    print("All completed GET and INCR intervals admitted a valid counter ordering")


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--rounds", type=int, default=2)
    args.add_argument("--count", type=int, default=64)
    opts = args.parse_args()
    if not 1 <= opts.rounds <= 100 or not 1 <= opts.count <= 10000:
        args.error("choose 1..100 rounds and 1..10000 increments per writer")
    validate([(1, 6, True, 1), (2, 4, False, 0), (5, 8, False, 1)])
    try:
        validate([(1, 2, True, 1), (3, 4, False, 0)])
    except AssertionError:
        pass
    else:
        raise AssertionError("stale fixture went undetected")
    with tempfile.TemporaryDirectory() as home:
        group = Group(home)
        try:
            run(group, opts.rounds, opts.count)
        finally:
            group.close()
