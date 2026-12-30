"""Offline conversion from a real 0.4.0 cluster. Supply the old executable as argv[1]."""

import subprocess
import sys
import tempfile
from pathlib import Path

import cluster
from cluster import Group


def exercise(home):
    new = cluster.server
    cluster.server = Path(sys.argv[1]).resolve(strict=True)
    g = Group(home)
    try:
        for i in range(3):
            g.start(i)
        leader = g.leader(25)
        c = g.clients[leader]
        assert c.mset({b"binary": b"\xff\0", "number": "100"})
        assert c.incr("number") == 101
        assert c.set("deadline", "short", ex=120)
        for i in list(g.nodes):
            g.kill(i)
        cluster.server = new
        for i in range(3):
            path = g.path(i) / "quorum" / "state"
            old = path.read_bytes()
            g.start(i)
            assert g.nodes[i].wait(5) != 0
            g.kill(i)
            assert path.read_bytes() == old
            command = [new, "migrate-cluster", g.config, str(i + 1)]
            subprocess.run(command, cwd=g.path(i), check=True, timeout=15)
            converted = path.read_bytes()
            assert converted.startswith(b"BQR2\n")
            assert (
                subprocess.run(
                    command, cwd=g.path(i), check=False, timeout=15
                ).returncode
                != 0
            )
            assert path.read_bytes() == converted
        for i in range(3):
            g.start(i)
        leader = g.leader(25)
        c = g.clients[leader]
        assert c.get("binary") == b"\xff\0" and c.get("number") == b"101"
        assert 0 < c.ttl("deadline") <= 120
        assert c.incr("number") == 102
        g.kill(leader)
        assert g.routed("GET", "number") == b"102"
        print(
            "Real 0.4.0 upgrade, expiry, duplicate migration rejection and failover passed"
        )
    finally:
        g.close()
        cluster.server = new


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as home:
        exercise(home)
