"""Exercise space exhaustion on private, deliberately undersized ephemeral filesystems."""

import os
import subprocess
import tempfile
from contextlib import ExitStack
from pathlib import Path

import cluster
import redis
from quorum_recovery import caught, state


def fill(folder):
    path = folder / "test-reservation"
    stats = os.statvfs(folder)
    assert stats.f_blocks * stats.f_frsize == 8 * 1024 * 1024
    assert folder.is_mount()
    with path.open("xb") as fp:
        os.posix_fallocate(fp.fileno(), 0, stats.f_bavail * stats.f_frsize)
    assert os.statvfs(folder).f_bavail == 0
    return path


def test():
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        home = Path(tmp)
        g = cluster.Group(home, server_args=("--peer-tcp",))
        for i in range(3):
            path = g.path(i)
            subprocess.run(
                [
                    "mount",
                    "-t",
                    "tmpfs",
                    "-o",
                    "size=8m,nosuid,nodev,mode=0700",
                    "tmpfs",
                    path,
                ],
                check=True,
            )
            stack.callback(subprocess.run, ["umount", path], check=True)
            subprocess.run(
                [cluster.server, "init-cluster", g.config, str(i + 1)],
                cwd=path,
                check=True,
            )
        stack.callback(g.close)
        for i in range(3):
            g.start(i)
        lead = g.leader(35)
        term = g.info(lead)["raft_term"]
        a, b = sorted(set(g.nodes) - {lead})
        c = g.clients[lead]
        payload = bytes(range(256)) * 512
        assert c.set("original", payload)
        for i in (a, b):
            caught(g, i, state(g, lead)["last"])
        before = (g.path(a) / "quorum" / "state").read_bytes()
        first = fill(g.path(a))
        assert c.set("survives", payload + b"s")
        assert c.get("survives") == payload + b"s"
        assert g.info(lead)["raft_term"] == term
        assert g.nodes[a].wait(8) != 0
        g.kill(a)
        assert (g.path(a) / "quorum" / "state").read_bytes() == before
        print(
            "One follower at 0 bytes available, healthy majority acknowledged 128 KiB, same term",
            flush=True,
        )
        first.unlink()
        g.start(a)
        caught(g, a, state(g, lead)["last"], seconds=40)
        assert c.set("second", payload + b"2")
        for i in (a, b):
            caught(g, i, state(g, lead)["last"])
        stable = g.info(lead)["commit_index"]
        print("Reclaimed space, repaired follower caught up", stable, flush=True)
        second = fill(g.path(b))
        g.kill(a)
        try:
            c.set("never", payload + b"n")
        except redis.ResponseError as ex:
            assert "outcome unknown" in str(ex), str(ex)
            print(
                "Last follower at zero bytes, refused to report success",
                str(ex),
                flush=True,
            )
        else:
            raise AssertionError("acknowledged a minority")
        assert (
            state(g, lead)["committed"] <= stable
            and state(g, lead)["last"] == stable + 1
        )
        assert g.nodes[b].wait(8) != 0
        g.kill(b)
        g.kill(lead)
        second.unlink()
        g.start(a)
        g.start(b)
        healthy = g.leader(40)
        db = g.clients[healthy]
        assert (
            db.get("never") is None
            and db.get("original") == payload
            and db.get("second") == payload + b"2"
        )
        assert db.set("recover", b"ok")
        g.start(lead)
        caught(g, lead, state(g, healthy)["last"], seconds=40)
        for i in list(g.nodes):
            g.kill(i)
        for i in range(3):
            g.start(i)
        primary = g.leader(45)
        assert g.clients[primary].mget(
            ["original", "survives", "second", "never", "recover"]
        ) == [payload, payload + b"s", payload + b"2", None, b"ok"]
        print(
            "Disk reclamation, orphan repair and complete process restart passed",
            flush=True,
        )


if __name__ == "__main__":
    assert __debug__ and os.geteuid() == 0
    test()
