"""Pressure run with exactly one reachable replica and periodic slow checkpoints."""

import argparse
import tempfile
import time

from cluster import Group
from quorum_recovery import caught, state


def exercise(g, count):
    for i in range(3):
        g.start(i)
    lead = g.leader(timeout=40)
    present, offline = sorted(set(g.nodes) - {lead})
    db = g.clients[lead]
    assert db.set("counter", 0)
    for i in range(4):
        assert db.set(f"entry:{i}", bytes([i]) * 160000)
    initial = g.info(lead)
    for n in [present, offline]:
        caught(g, n, initial["commit_index"])
    g.kill(present)
    trace = g.home / "pressure.trace"
    g.start(
        present,
        prefix=[
            "strace",
            "-D",
            "-q",
            "-o",
            str(trace),
            "-e",
            "trace=fsync",
            "-e",
            "inject=fsync:delay_enter=850ms:when=1+21",
        ],
    )
    caught(g, present, initial["commit_index"])
    assert g.leader(timeout=30) == lead
    g.kill(offline)
    time.sleep(0.7)
    started = time.monotonic()
    for i in range(1, count + 1):
        assert db.incr("counter") == i
        if i % 64 == 0 or (initial["commit_index"] + i) % 256 == 0:
            assert int(db.get("counter")) == i
        if i % 512 == 0:
            report = g.info(lead)
            assert report["raft_term"] == initial["raft_term"]
            print(
                i,
                "increments",
                "index",
                report["commit_index"],
                "checkpoint",
                report["snapshot_index"],
                "extended waits",
                report["extended_ack_waits"],
                flush=True,
            )
    end = g.info(lead)
    assert end["local_read_checks"] == 0 and end["raft_term"] == initial["raft_term"]
    assert end["extended_ack_waits"] and "DELAYED" in trace.read_text()
    assert state(g, present)["last"] == state(g, lead)["last"] == end["log_index"]
    print(
        "elapsed",
        round(time.monotonic() - started, 2),
        "s, leader term",
        end["raft_term"],
        "delayed sync calls",
        trace.read_text().count("DELAYED"),
        flush=True,
    )
    g.start(offline)
    caught(g, offline, end["commit_index"], seconds=45)
    g.kill(lead)
    replacement = g.leader(timeout=30)
    assert int(g.clients[replacement].get("counter")) == count
    g.start(lead)
    g.leader(timeout=30)
    for i in list(g.nodes):
        g.kill(i)
    for i in range(3):
        g.start(i)
    c = g.clients[g.leader(timeout=30)]
    assert int(c.get("counter")) == count
    for i in range(4):
        assert c.get(f"entry:{i}") == bytes([i]) * 160000
    print("Rejoined snapshot, leader loss and complete restart verified", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=2048)
    args = ap.parse_args()
    if not 512 <= args.count <= 65536:
        ap.error("choose 512 through 65536 writes")
    with tempfile.TemporaryDirectory() as root:
        group = Group(root, server_args=("--peer-tcp",))
        try:
            exercise(group, args.count)
        finally:
            group.close()
