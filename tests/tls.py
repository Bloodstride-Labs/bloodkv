"""Create temporary localhost certificates and exercise the installed protocol."""

import concurrent.futures
import contextlib
import secrets
import socket
import subprocess
import tempfile
import time
from pathlib import Path

import redis

root = Path(__file__).resolve().parents[1]
server = root / "out/bloodkv"
cli = root / "out/bloodkv-cli"


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def keys(home, hosts=()):
    for name in ["localhost", "unrelated"]:
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-keyout",
                name + ".key",
                "-out",
                name + ".crt",
                "-days",
                "1",
                "-subj",
                "/CN=" + name,
                "-addext",
                "subjectAltName=DNS:"
                + name
                + ("".join(",IP:" + h for h in hosts) if name == "localhost" else ""),
            ],
            cwd=home,
            check=True,
            capture_output=True,
        )
        (home / (name + ".key")).chmod(0o600)
    secret = secrets.token_hex(24)
    (home / "password").write_text(secret + "\n")
    (home / "password").chmod(0o600)
    return secret


def client(home, p, secret, *, host="localhost"):
    return redis.Redis(
        host=host,
        port=p,
        password=secret,
        ssl=True,
        ssl_ca_certs=str(home / "localhost.crt"),
        ssl_check_hostname=True,
        socket_timeout=6,
        socket_connect_timeout=2,
    )


@contextlib.contextmanager
def start(home, p, secret, *extra):
    args = [
        server,
        "serve",
        "--port",
        str(p),
        "--tls-cert",
        "localhost.crt",
        "--tls-key",
        "localhost.key",
        "--password-file",
        "password",
        *extra,
    ]
    proc = subprocess.Popen(args, cwd=home)
    db = client(home, p, secret)
    try:
        for _ in range(80):
            assert proc.poll() is None
            try:
                if db.ping():
                    break
            except redis.ConnectionError:
                time.sleep(0.05)
        else:
            raise TimeoutError()
        yield db, proc
    finally:
        db.close()
        if proc.poll() is None:
            proc.terminate()
        proc.wait(8)


def test():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        secret = keys(home)
        p = port()
        with start(home, p, secret) as (db, proc):

            def run(ca, name):
                return subprocess.run(
                    [
                        cli,
                        "-p",
                        str(p),
                        "--tls-ca",
                        ca,
                        "--tls-name",
                        name,
                        "--password-file",
                        "password",
                        "PING",
                    ],
                    cwd=home,
                    timeout=7,
                    capture_output=True,
                    check=False,
                )

            assert run("localhost.crt", "localhost").stdout == b"PONG\n"
            assert run("localhost.crt", "wrong.example").returncode != 0
            assert run("unrelated.crt", "localhost").returncode != 0
            with socket.create_connection(("127.0.0.1", p), timeout=2) as s:
                s.sendall(b"*1\r\n$4\r\nPING\r\n")
                try:
                    assert b"PONG" not in s.recv(1024)
                except ConnectionResetError:
                    pass
            with socket.create_connection(("127.0.0.1", p), timeout=2):
                assert db.ping()
                data = bytes(range(256)) * 2048
                assert db.set(b"\x00\xfa", data)
                assert db.get(b"\x00\xfa") == data

                def load(i):
                    pipe = db.pipeline(transaction=False)
                    for j in range(100):
                        pipe.set(f"{i}:{j}", b"value")
                        pipe.get(f"{i}:{j}")
                    assert pipe.execute() == [True, b"value"] * 100

                with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                    list(pool.map(load, range(8)))
                assert db.ping() and proc.poll() is None
            print(
                "TLS CLI, hostname and CA verification, binary data, stalled handshakes and pipelines passed"
            )
        for flags in [
            ["--tls-cert", "localhost.crt", "--tls-key", "unrelated.key"],
            ["--tls-key", "localhost.key"],
            ["--bind", "127.0.0.2"],
        ]:
            assert (
                subprocess.run(
                    [server, "serve", "-p", str(p), *flags],
                    cwd=home,
                    timeout=3,
                    capture_output=True,
                    check=False,
                ).returncode
                != 0
            )


if __name__ == "__main__":
    test()
