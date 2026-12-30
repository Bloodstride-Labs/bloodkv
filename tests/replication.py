"""TLS full sync, partial catch-up and read-only behavior on loopback."""

import contextlib
import os
import subprocess
import tempfile
import time
from pathlib import Path

import redis
from tls import keys, port, server, start


def wait(predicate):
    for _ in range(160):
        try:
            if predicate():
                return
        except redis.BusyLoadingError:
            pass
        time.sleep(0.05)
    raise AssertionError("replica did not converge")


def read_only(client):
    for cmd in [
        ("SET", "a", "x"),
        ("MSET", "a", "b"),
        ("GETDEL", "a"),
        ("SAVE",),
        ("EXPIRE", "a", 2),
        ("DEL", "a"),
        ("INCR", "counter"),
        ("REWRITEAOF",),
    ]:
        try:
            client.execute_command(*cmd)
        except redis.ReadOnlyError:
            continue
        raise AssertionError(cmd[0])


def test():
    with tempfile.TemporaryDirectory() as folder, contextlib.ExitStack() as run:
        home = Path(folder)
        secret = keys(home)
        p = port()
        primary = ["--appendonly", "primary.log", "--allow-replication"]
        options = [
            "--appendonly",
            "replica.log",
            "--replica-of",
            f"127.0.0.1:{p}",
            "--upstream-ca",
            "localhost.crt",
            "--upstream-name",
            "localhost",
        ]
        leader, proc = run.enter_context(start(home, p, secret, *primary))
        body = os.urandom(524288)
        assert leader.set("base", body)
        assert leader.set("counter", "0")
        follower, replica = run.enter_context(start(home, port(), secret, *options))
        wait(lambda: follower.get("base") == body)
        read_only(follower)
        assert follower.info("replication")["master_link_status"] == "up"
        leader.mset({"x": "one", "y": "two"})
        leader.set("transient", "value", px=1200)
        for _ in range(20):
            leader.incr("counter")
        wait(lambda: follower.get("counter") == b"20")
        assert follower.mget("x", "y") == [b"one", b"two"]
        assert follower.pttl("transient") <= leader.pttl("transient") + 200
        wait(lambda: follower.get("transient") is None)
        proc.kill()
        proc.wait(3)
        wait(lambda: follower.info("replication")["master_link_status"] == "down")
        assert follower.get("counter") == b"20"
        read_only(follower)
        leader, proc = run.enter_context(start(home, p, secret, *primary))
        leader.delete("x")
        leader.incr("counter")
        wait(lambda: follower.get("counter") == b"21")
        assert follower.get("x") is None
        replica.kill()
        replica.wait(4)
        leader.mset({"missed": body, "x": "changed"})
        follower, replica = run.enter_context(start(home, port(), secret, *options))
        wait(lambda: follower.get("missed") == body)
        assert leader.execute_command("REWRITEAOF") == b"OK"
        leader.set("new-generation", "ok")
        wait(lambda: follower.get("new-generation") == b"ok")
        assert follower.get("base") == body
        wait(
            lambda: (
                (home / "replica.log").read_bytes()
                == (home / "primary.log").read_bytes()
            )
        )
        assert secret.encode() not in (home / "primary.log").read_bytes()
        assert follower.info("replication")["role"] == "slave"
        assert leader.info("replication")["role"] == "master"
        print(
            "Full and incremental sync, read-only replica, outage, restart and generation changes passed"
        )
        replica.terminate()
        replica.wait(4)
        bad = options[:-1] + ["wrong.example"]
        follower, replica = run.enter_context(start(home, port(), secret, *bad))
        time.sleep(0.5)
        assert follower.info("replication")["master_link_status"] == "down"
        try:
            follower.get("base")
        except redis.BusyLoadingError:
            pass
        else:
            raise AssertionError("served stale data before first validated sync")
        existing = home / "other.log"
        existing.write_bytes(b"existing user data")
        reject = subprocess.run(
            [
                server,
                "serve",
                "--port",
                str(port()),
                "--tls-cert",
                "localhost.crt",
                "--tls-key",
                "localhost.key",
                "--password-file",
                "password",
                "--appendonly",
                "other.log",
                *options[2:],
            ],
            cwd=home,
            timeout=3,
            capture_output=True,
            check=False,
        )
        assert reject.returncode != 0 and existing.read_bytes() == b"existing user data"
        print("Invalid peer identity rejected and unrelated log preserved")


if __name__ == "__main__":
    test()
