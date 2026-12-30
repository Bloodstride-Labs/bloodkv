"""Check durability, generation rotation, corrupt input and partial writes."""

import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import redis
from tls import port, server


@contextmanager
def instance(home, file="db.aof", limited=False):
    p = port()
    command = [server, "serve", "--appendonly", file, "-p", str(p)]
    if limited:
        # Only the test process sees this small file-size limit.
        command = [
            "env",
            "--ignore-signal=XFSZ",
            "prlimit",
            "--fsize=4096:4096",
            "--",
            *command,
        ]
    proc = subprocess.Popen(command, cwd=home)
    db = redis.Redis(host="127.0.0.1", port=p, socket_timeout=4)
    try:
        for _ in range(100):
            if proc.poll() is not None:
                raise RuntimeError(proc.returncode)
            try:
                if db.ping():
                    break
            except redis.ConnectionError:
                time.sleep(0.03)
        else:
            raise TimeoutError()
        yield db, proc
    finally:
        db.close()
        if proc.poll() is None:
            proc.terminate()
        proc.wait(4)


def rejected(home, *args):
    result = subprocess.run(
        [server, "serve", "-p", str(port()), *args],
        cwd=home,
        timeout=2,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 2, (args, result.returncode)


with tempfile.TemporaryDirectory() as folder:
    home = Path(folder)
    journal = home / "db.aof"
    rejected(home, "--snapshot", "snapshot", "--appendonly", "log")
    with instance(home) as (db, proc):
        rejected(home, "--appendonly", journal.name)
        assert db.set("never-extend", "expire", px=100)
        assert db.set("kept", "v", ex=600)
        assert db.persist("kept")
        assert db.incr("n") == 1
        assert db.incrby("n", 41) == 42
        assert db.decr("n") == 41
        assert db.set("drop", "bye")
        assert db.delete("drop", "missing") == 1
        assert db.set("gone", "value")
        assert db.execute_command("GETDEL", "gone") == b"value"
        assert db.execute_command(
            "MSET", "duplicate", "first", "duplicate", "last", b"binary\0", b"\xff"
        )
        before = journal.stat().st_size
        assert not db.set("kept", "overwritten", nx=True)
        assert not db.msetnx({"kept": "no", "other": "no"})
        assert journal.stat().st_size == before
        assert db.msetnx({"one": b"1", "two": b"2"})
        proc.kill()
        proc.wait(3)
    time.sleep(0.13)
    with instance(home) as (db, _):
        assert db.get("never-extend") is None
        assert db.mget(
            "n", "kept", "drop", "gone", "duplicate", b"binary\0", "one", "two"
        ) == [b"41", b"v", None, None, b"last", b"\xff", b"1", b"2"]
        assert db.ttl("kept") == -1
        for _ in range(25):
            db.set("hot", "overwritten")
        before = db.execute_command("AOFINFO")
        assert db.execute_command("REWRITEAOF") == b"OK"
        after = db.execute_command("AOFINFO")
        assert before.split()[0] != after.split()[0] and int(before.split()[1]) > int(
            after.split()[1]
        )
        assert db.set("final", b"last")
    data = journal.read_bytes()
    assert (journal.stat().st_mode & 0o077) == 0
    for bad in (data[:-1], data.replace(b"last", b"lost", 1), data[:20]):
        path = home / "bad.aof"
        path.write_bytes(bad)
        path.chmod(0o600)
        rejected(home, "--appendonly", "bad.aof")
        assert path.read_bytes() == bad
    print(
        "AOF crash, absolute TTL, binary batches, lock, compaction and corruption checks passed"
    )
    with instance(home, "fail.aof", True) as (db, proc):
        assert db.set("stable", "ok")
        try:
            db.set("overflow", b"x" * 32768)
        except (redis.ConnectionError, redis.TimeoutError):
            pass
        else:
            raise AssertionError("short write was acknowledged")
        assert proc.wait(5) == 1
    rejected(home, "--appendonly", "fail.aof")
    print("Storage error stopped service before acknowledgement")

    def repair(source, target):
        return subprocess.run(
            [server, "recover-aof", source, target],
            cwd=home,
            timeout=8,
            capture_output=True,
            check=False,
        )

    assert repair("fail.aof", "repaired.aof").returncode == 0
    assert repair("fail.aof", "repaired.aof").returncode != 0
    with instance(home, "repaired.aof") as (db, _):
        assert db.get("stable") == b"ok" and db.get("overflow") is None
    damaged = home / "bad.aof"
    damaged.write_bytes(data.replace(b"last", b"lost", 1))
    assert repair("bad.aof", "no.aof").returncode != 0
    assert not (home / "no.aof").exists() and journal.read_bytes() == data
    print("Offline tail recovery wrote a fresh file and refused checksum damage")
