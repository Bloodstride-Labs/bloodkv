"""Check recovery after local storage errors in a private temporary database."""

import contextlib
import os
import shutil
import signal
import subprocess
import tempfile
import time
from collections import Counter
from pathlib import Path

import redis
from tls import port, server

SYSCALLS = ("write", "writev", "fdatasync", "fsync", "rename", "renameat", "renameat2")
BEFORE = [b"backup", b"9"]
AFTER = [b"updated", b"42"]


@contextlib.contextmanager
def serve(home, mode, trace=None, inject=None):
    addr = port()
    command = [server, "serve", mode, "data", "-p", str(addr)]
    if trace:
        opts = [
            "strace",
            "-q",
            "-yy",
            "-o",
            trace,
            "-e",
            "trace=" + ",".join(SYSCALLS),
        ]
        if inject:
            opts.extend(["-e", "inject=" + inject])
        command = opts + command
    proc = subprocess.Popen(
        command, cwd=home, start_new_session=True, stderr=subprocess.PIPE, text=True
    )
    db = redis.Redis(
        host="127.0.0.1", port=addr, socket_timeout=5, retry_on_timeout=False
    )
    try:
        for _ in range(200):
            if proc.poll() is not None:
                raise RuntimeError(proc.stderr.read())
            try:
                if db.ping():
                    break
            except redis.ConnectionError:
                time.sleep(0.02)
        else:
            raise TimeoutError("test server did not start")
        yield db
    finally:
        db.close()
        if proc.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(5)
        proc.stderr.close()


def boundaries(trace, home):
    seen = Counter()
    points = []
    for row in trace.read_text().splitlines():
        call = row.split("(", 1)[0]
        if call not in SYSCALLS:
            continue
        seen[call] += 1
        if call in ("write", "writev") and f"<{home}/" not in row:
            continue
        points.append((call, seen[call]))
    return points


def exercise(home, operation, inject=None):
    mode = "--snapshot" if operation == "save" else "--appendonly"
    trace = home / "trace"
    with serve(home, mode, trace, inject) as db:
        assert db.mget("value", "revision") == BEFORE
        if operation == "save":
            assert db.mset({"value": AFTER[0], "revision": AFTER[1]})
        try:
            if operation == "save":
                result = db.save()
            elif operation == "rewrite":
                result = db.execute_command("REWRITEAOF")
            else:
                result = db.mset({"value": AFTER[0], "revision": AFTER[1]})
        except (redis.ConnectionError, redis.ResponseError):
            if not inject:
                raise
        else:
            assert not inject and result in (True, b"OK"), (inject, result)
    if inject:
        if "signal=SIGKILL" in inject:
            assert "SIGKILL" in trace.read_text(), (
                operation,
                inject,
                trace.read_text()[-350:],
            )
        else:
            assert "INJECTED" in trace.read_text(), (operation, inject)
    with serve(home, mode) as db:
        values = db.mget("value", "revision")
        if operation == "rewrite":
            assert values == BEFORE
        elif not inject:
            assert values == AFTER
        else:
            # Sync failure can leave a complete but unacknowledged operation.
            assert values in (BEFORE, AFTER), (operation, inject, values)
        assert db.set("restart", "ok")
        if mode == "--snapshot":
            assert db.save()
    with serve(home, mode) as db:
        assert db.get("restart") == b"ok"
        assert db.mget("value", "revision") == values
    return boundaries(trace, home)


def verify(operation):
    mode = "--snapshot" if operation == "save" else "--appendonly"
    with tempfile.TemporaryDirectory() as root:
        seed = Path(root) / "seed"
        seed.mkdir()
        with serve(seed, mode) as db:
            assert db.mset({"value": BEFORE[0], "revision": BEFORE[1]})
            if mode == "--snapshot":
                assert db.save()
        reference = Path(root) / "reference"
        shutil.copytree(seed, reference)
        points = exercise(reference, operation)
        assert any(c.startswith("write") for c, _ in points), points
        assert any(c in ("fsync", "fdatasync") for c, _ in points), points
        if operation != "append":
            assert any(c.startswith("rename") for c, _ in points), points
            assert sum(c in ("fsync", "fdatasync") for c, _ in points) >= 2, points
        for i, (call, n) in enumerate(points):
            for fault in ["error=EIO", "signal=SIGKILL"]:
                home = Path(root) / f"case{i}-{fault.split('=')[0]}"
                shutil.copytree(seed, home)
                exercise(home, operation, f"{call}:{fault}:when={n}")
        print(
            operation,
            "refused success at",
            points,
            "and recovered complete pairs twice",
            flush=True,
        )


if __name__ == "__main__":
    for operation in ["save", "append", "rewrite"]:
        verify(operation)
