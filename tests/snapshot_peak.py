"""Fill the standalone store while keeping 63 authenticated TLS peers open."""

import contextlib
import os
import socket
import ssl
import subprocess
import tempfile
import time
from pathlib import Path

import redis
from tls import client, keys, port

server = Path(
    os.environ.get("ENGINE", Path(__file__).resolve().parents[1] / "out/bloodkv")
).resolve(strict=True)


def memory(pid):
    report = Path(f"/proc/{pid}/status").read_text()
    return {
        name: int(line.split()[1])
        for name in ["VmRSS", "VmHWM"]
        for line in report.splitlines()
        if line.startswith(name + ":")
    }


@contextlib.contextmanager
def start(home, secret):
    addr = port()
    proc = subprocess.Popen(
        [
            server,
            "serve",
            "-p",
            str(addr),
            "--snapshot",
            "cart.bkv",
            "--password-file",
            "password",
            "--tls-cert",
            "localhost.crt",
            "--tls-key",
            "localhost.key",
        ],
        cwd=home,
    )
    db = client(home, addr, secret)
    try:
        for _ in range(300):
            if proc.poll() != None:
                raise RuntimeError(proc.returncode)
            try:
                if db.ping():
                    break
            except redis.ConnectionError:
                time.sleep(0.02)
        else:
            raise TimeoutError("server")
        yield db, proc, addr
    finally:
        db.close()
        if proc.poll() is None:
            proc.kill()
        proc.wait(10)


def value(i, round):
    length = 524288 if i != 63 else 524288 - 512
    return bytes([i, round]) * (length // 2)


with tempfile.TemporaryDirectory(prefix="snapshot-load-") as tmp:
    home = Path(tmp)
    secret = keys(home)
    ctx = ssl.create_default_context(cafile=str(home / "localhost.crt"))
    with start(home, secret) as (db, process, addr):
        for i in range(64):
            assert db.set(f"row:{i:02d}", value(i, 0))
        try:
            db.set("extra", bytes(512))
        except redis.ResponseError as e:
            assert "limit" in str(e)
        else:
            raise AssertionError("capacity not enforced")
        print("full store KiB", memory(process.pid), flush=True)
        with contextlib.ExitStack() as stack:
            peers = []
            for i in range(63):
                raw = socket.create_connection(("127.0.0.1", addr), timeout=8)
                s = stack.enter_context(
                    ctx.wrap_socket(raw, server_hostname="localhost")
                )
                auth = secret.encode()
                s.sendall(b"*2\r\n$4\r\nAUTH\r\n$%d\r\n" % len(auth) + auth + b"\r\n")
                assert s.recv(32) == b"+OK\r\n"
                s.sendall(
                    b"*3\r\n$3\r\nSET\r\n$4\r\nhold\r\n$524288\r\n" + b"x" * 235000
                )
                peers.append(s)
            print(
                "64 connections, unfinished frames KiB", memory(process.pid), flush=True
            )
            for phase in range(1, 7):
                for i in range(0, 64, 8):
                    assert db.set(f"row:{i:02d}", value(i, phase))
                assert db.save()
                assert db.get("hold") is None
                assert db.ping()
                print("checkpoint", phase, "KiB", memory(process.pid), flush=True)
            # Finish a partial command on every connection without exceeding
            # the store. The oversized insertion should fail atomically.
            for s in peers:
                s.sendall(b"x" * (524288 - 235000) + b"\r\n")
                assert s.recv(200).startswith(b"-OOM")
            assert db.get("hold") is None
    with start(home, secret) as (db, p, addr):
        for i in range(64):
            assert db.get(f"row:{i:02d}") == value(i, 0 if i % 8 else 6)
        assert db.get("hold") is None
        print(
            "Verified 64 rows, no partial update after kill. Restore KiB",
            memory(p.pid),
            flush=True,
        )
