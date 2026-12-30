"""Inspect two durable copies at ACK time, snapshot installation, fencing and invalid configurations."""

import json
import os
import signal
import subprocess
import tempfile
import time
import zlib

import redis
from cluster import Group, refused


def state(g, i):
    """Decode and check each frame without asking the running node."""
    raw = (g.path(i) / "quorum" / "state").read_bytes()
    assert raw[:5] == b"BQR2\n"
    pos = 5
    chain = 0
    rows = {}
    meta = None
    while pos < len(raw):
        assert pos + 8 <= len(raw)
        size = int.from_bytes(raw[pos : pos + 4], "little")
        expected = int.from_bytes(raw[pos + 4 : pos + 8], "little")
        pos += 8
        data = raw[pos : pos + size]
        assert size and len(data) == size
        chain = zlib.crc32(data, chain)
        assert expected == chain
        if meta is None:
            meta = json.loads(data)
            required = meta["last"]
            meta["last"] = meta["floor"]
        elif data.startswith(b"C"):
            commit = int(data[1:])
            assert meta["committed"] < commit <= meta["last"]
            meta["committed"] = commit
        else:
            assert data.startswith(b"*3\r\n")
            index = int(data.split(b"\r\n", 3)[2])
            assert index == meta["last"] + 1
            meta["last"] = index
            rows[index] = data
        pos += size
    assert meta["last"] >= required
    meta["entries"] = rows
    return meta


def caught(g, node, minimum, seconds=25):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if g.info(node)["commit_index"] >= minimum:
                return
        except (redis.ConnectionError, redis.TimeoutError):
            pass
        time.sleep(0.15)
    raise AssertionError((node, minimum, state(g, node)))


def exercise(g):
    for i in range(3):
        g.start(i)
    lead = g.leader()
    down, other = sorted(set(g.nodes) - {lead})
    g.kill(down)
    masters = g.clients[lead]
    assert masters.set("sync-check", "must-exist-before-ack")
    index = state(g, lead)["last"]
    assert state(g, other)["last"] == index
    stored = [state(g, i)["entries"][index] for i in (lead, other)]
    assert stored[0] == stored[1] and b"must-exist-before-ack" in stored[0]
    print("Matching durable entry on the only two available nodes at ACK", flush=True)
    # Make the snapshot larger than a single transfer chunk.
    big = os.urandom(160000)
    assert masters.mset({"guard": "yes", "short": "ok"})
    for n in range(4):
        assert masters.set(f"large:{n}", big)
    assert masters.set("counter", 0)
    for i in range(270):
        assert masters.incr("counter") == i + 1
    idx = state(g, lead)["last"]
    assert state(g, lead)["floor"] >= 256
    assert len(state(g, lead)["entries"]) < 30
    g.start(down)
    caught(g, down, idx)
    assert state(g, down)["floor"] >= 256
    print("Lagged voter installed multi-chunk snapshot and caught up", flush=True)
    g.kill(lead)
    primary = g.leader(timeout=20)
    assert g.clients[primary].get("counter") == b"270"
    for n in range(4):
        assert g.clients[primary].get(f"large:{n}") == big
    assert g.clients[primary].get("sync-check") == b"must-exist-before-ack"
    assert g.clients[primary].incr("counter") == 271
    g.start(lead)
    caught(g, lead, state(g, primary)["last"])
    # Simultaneous partition. Two stopped peers must not let the
    # isolated leader return a success reply, even on an existing socket.
    blocked = sorted(set(g.nodes) - {primary})
    try:
        for i in blocked:
            g.nodes[i].send_signal(signal.SIGSTOP)
        refused(lambda: g.clients[primary].set("blocked", "x"))
        refused(lambda: g.clients[primary].get("counter"))
    finally:
        for i in blocked:
            g.nodes[i].send_signal(signal.SIGCONT)
    primary = g.leader(timeout=25)
    assert g.clients[primary].get("blocked") is None
    assert g.clients[primary].get("counter") == b"271"
    # A client credential does not authorize the private election path.
    try:
        g.clients[primary].execute_command(
            "BKV.RAFT", g.secret, "wrong", "1", "vote", "99", "0", "0", "0", "0", ""
        )
    except redis.AuthenticationError:
        pass
    else:
        raise AssertionError("client could impersonate a voter")
    assert g.routed("GET", "counter") == b"271"
    print("Suspended peers, stale state and credential separation passed", flush=True)
    for i in list(g.nodes):
        g.kill(i)
    for i in range(3):
        g.start(i)
    primary = g.leader(timeout=20)
    assert g.clients[primary].get("counter") == b"271"
    assert g.clients[primary].get("large:3") == big
    print("Compacted state restored after complete stop", flush=True)
    proc = g.nodes[primary]
    cmd = proc.args
    g.kill(primary)

    def reject():
        r = subprocess.run(
            cmd, cwd=g.path(primary), timeout=4, capture_output=True, check=False
        )
        assert r.returncode != 0

    contents = g.config.read_text()
    cfg = json.loads(contents)
    cfg["voters"].reverse()
    g.config.write_text(json.dumps(cfg))
    reject()
    g.config.write_text(contents)
    path = g.path(primary) / "quorum" / "state"
    old = path.read_bytes()
    path.write_bytes(old[:-1] + bytes([old[-1] ^ 1]))
    reject()
    print("Reordered membership and corrupt voter state refused")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as home:
        group = Group(home)
        try:
            exercise(group)
        finally:
            group.close()
