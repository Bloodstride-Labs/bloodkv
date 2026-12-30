"""Exercise negotiated TCP read confirmations and connection fencing."""

import argparse
import socket
import ssl
import tempfile
from contextlib import contextmanager
from pathlib import Path

import cluster
from quorum_recovery import caught, state


def frame(*args):
    data = [x if isinstance(x, bytes) else str(x).encode() for x in args]
    return b"*%d\r\n" % len(data) + b"".join(
        b"$%d\r\n" % len(x) + x + b"\r\n" for x in data
    )


@contextmanager
def link(g, i):
    ctx = ssl.create_default_context(cafile=str(g.home / "localhost.crt"))
    with (
        socket.create_connection(("127.0.0.1", g.ports[i]), timeout=5) as raw,
        ctx.wrap_socket(raw, server_hostname="localhost") as conn,
    ):
        yield conn


def expect(s, wire):
    data = b""
    while len(data) < len(wire):
        chunk = s.recv(512)
        assert chunk
        data += chunk
        assert wire.startswith(data), data[:80]


def exercise(g, old):
    for i in range(3):
        g.start(i)
    leader = g.leader(35)
    follower, other = sorted(set(g.nodes) - {leader})
    db = g.clients[leader]
    assert db.set(b"k", b"first")
    index = g.info(leader)["commit_index"]
    for n in (follower, other):
        caught(g, n, index)
    assert db.get("k") == b"first"
    start = g.info(leader)
    for _ in range(512):
        assert db.get("k") == b"first"
    end = g.info(leader)
    compact = end["compact_read_checks"] - start["compact_read_checks"]
    size = end["probe_request_bytes"] - start["probe_request_bytes"]
    assert compact >= 510 and size < 512 * 50, (compact, size)
    assert end["rpc_read_checks"] - start["rpc_read_checks"] == 512
    assert end["local_read_checks"] == end["pipeline_gets"] == 0
    print("512 fresh votes, compact", compact, "probe bytes", size, flush=True)
    term = end["raft_term"]
    request = frame("BKV.R1", term, index)
    ack = frame(term, 1, index)
    with link(g, follower) as fresh:
        fresh.sendall(request)
        assert fresh.recv(128).startswith(b"-NOAUTH")
    with link(g, follower) as fresh:
        fresh.sendall(frame("AUTH", g.secret))
        expect(fresh, b"+OK\r\n")
        fresh.sendall(request)
        assert fresh.recv(128).startswith(b"-MOVED")
    roster = state(g, follower)["roster"]
    offer = frame(
        "BKV.RAFT",
        g.peer.read_bytes(),
        roster,
        leader + 1,
        "append",
        term,
        index,
        term,
        index,
        0,
        "read/1",
    )
    print(
        "Full negotiation bytes",
        len(offer),
        "short request bytes",
        len(request),
        flush=True,
    )
    with link(g, follower) as peer:
        peer.sendall(offer)
        expect(peer, frame(term, "R1", index))
        for split in range(1, len(request)):
            peer.sendall(request[:split])
            peer.sendall(request[split:])
            expect(peer, ack)
        assert db.set("k", "second")
        caught(g, follower, g.info(leader)["commit_index"])
        peer.sendall(request)
        assert peer.recv(128).startswith(b"-ERR")
    assert all(db.get("k") == b"second" for _ in range(20))
    print(
        "Fragmentation, client isolation and stale prefix rejection passed", flush=True
    )
    if old:
        g.kill(follower)
        modern = cluster.server
        try:
            cluster.server = old
            g.start(follower)
        finally:
            cluster.server = modern
        caught(g, follower, g.info(leader)["commit_index"])
        g.kill(other)
        assert db.set("legacy", "kept")
        assert db.get("legacy") == b"kept"
        start = g.info(leader)
        for _ in range(128):
            assert db.get("legacy") == b"kept"
        end = g.info(leader)
        assert start["compact_read_checks"] == end["compact_read_checks"]
        assert end["rpc_read_checks"] - start["rpc_read_checks"] == 128
        print("Older voter answered all 128 requests with full frames", flush=True)
    else:
        g.kill(other)
        assert db.get("k") == b"second"
    g.kill(follower)
    cluster.refused(lambda: db.get("k"))
    print("Leader with no reachable voter refused a serial read", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--previous", type=Path)
    args = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        g = cluster.Group(tmp, server_args=("--peer-tcp",))
        try:
            exercise(g, args.previous.resolve(strict=True) if args.previous else None)
        finally:
            g.close()
