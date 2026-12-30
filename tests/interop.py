"""Real clients, a private reference Redis, and disposable storage."""
import concurrent.futures
import contextlib
import pathlib
import socket
import subprocess
import tempfile
import time
import redis

root = pathlib.Path(__file__).resolve().parents[1]
server = root / "out/bloodkv"
cli = root / "out/bloodkv-cli"

def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]

@contextlib.contextmanager
def running(cwd, reference=False):
    p = port()
    args = (["redis-server", "--port", str(p), "--bind", "127.0.0.1", "--save", "",
             "--appendonly", "no", "--loglevel", "warning"] if reference else
            [server, "serve", "-p", str(p), "--snapshot", "db.bkv"])
    proc = subprocess.Popen(args, cwd=cwd)
    client = redis.Redis(host="127.0.0.1", port=p, socket_timeout=4)
    try:
        for _ in range(100):
            if proc.poll() is not None:
                raise RuntimeError(f"server exited {proc.returncode}")
            try:
                if client.ping():
                    break
            except redis.ConnectionError:
                time.sleep(.04)
        else:
            raise RuntimeError("server did not start")
        yield client, p
        assert proc.poll() is None
    finally:
        client.close()
        proc.terminate()
        proc.wait(8)

def exercise(db):
    replies = []
    for args in [
        ("MSET", "batch","left", "batch","right", b"binary\0",b"\xff"),
        ("MSETNX","batch","x","absent","y"), ("GETDEL","batch"),
        ("MGET",b"binary\0","batch","absent"), ("DEL",b"binary\0"),
        ("ECHO", b"\xff\0\r\n"), ("GET", "none"), ("SET", b"x\xff", b"\0\xff"),
        ("GET", b"x\xff"), ("SET", "foo", "a", "NX"), ("SET", "foo", "b", "NX"),
        ("SET", "foo", "c", "XX"), ("EXISTS", "foo", "foo", "absent"),
        ("SET", "z", ""), ("MGET", "foo", "z", "absent", b"x\xff"),
        ("DEL", "foo", "foo", "absent"), ("INCR", "n"), ("INCRBY", "n", -3),
        ("DECR", "n"), ("EXPIRE", "n", 30), ("PERSIST", "n"), ("TTL", "n"),
        ("EXPIRE", "n", 0), ("PTTL", "n"), ("DBSIZE",)
    ]:
        replies.append(db.execute_command(*args))
    return replies

with tempfile.TemporaryDirectory() as home:
    with running(home, True) as (ref, rp), running(home) as (db, p):
        assert exercise(ref) == exercise(db)
        assert subprocess.check_output(["redis-cli", "-p", str(p), "PING"]) == b"PONG\n"
        for endpoint in (p, rp):
            assert subprocess.check_output([cli, "-p", str(endpoint), "SET", "one", "value"]) == b"OK\n"
            assert subprocess.check_output([cli, "-p", str(endpoint), "GET", "one"]) == b"value\n"
        print("Redis differential and both CLIs passed", flush=True)
        with socket.create_connection(("127.0.0.1", p), timeout=3) as s:
            for data in (b"*2\r",b"\n$4\r\nECHO\r\n$4\r\nA",b"\0\r\n\r\n*1\r\n$4\r\nPING\r\n"):
                s.sendall(data)
                time.sleep(.02)
                assert db.ping()
            assert s.recv(17, socket.MSG_WAITALL) == b"$4\r\nA\0\r\n\r\n+PONG\r\n"
        with socket.create_connection(("127.0.0.1", p), timeout=3) as s:
            s.sendall(b"*1\r\n$99999999\r\n")
            assert s.recv(200).startswith(b"-ERR ")
        large = bytes(range(256)) * 2048
        assert db.set("max",large)
        assert db.get("max") == large
        db.set("expires","v",px=2000)
        assert 0 < db.pttl("expires") <= 2000
        assert db.pexpire("expires",45)
        time.sleep(.08)
        assert db.get("expires") is None
        assert db.set("maxint",2**63-1)
        for key in ["maxint","one"]:
            try:
                db.incr(key)
            except redis.ResponseError:
                pass
            else:
                raise AssertionError("bad increment accepted")
        assert db.get("maxint")==str(2**63-1).encode()
        print("Partial frames, binary limits, malformed requests, TTL and overflow passed",flush=True)
        def pipeline(index):
            pipe = db.pipeline(transaction=False)
            for n in range(250):
                pipe.incr("counter")
                pipe.set(f"worker{index}",str(n))
            return pipe.execute()
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            results=list(pool.map(pipeline,range(12)))
        assert sorted(i for part in results for i in part[::2]) == list(range(1,3001))
        assert all(db.get(f"worker{i}")==b"249" for i in range(12))
        print("12 clients and 6000 pipelined commands passed",flush=True)
        assert db.set("brief","v",px=100)
        assert db.save()
        assert db.set("unsaved","after")
        other=subprocess.run([server,"serve","-p",str(port()),"--snapshot","db.bkv"],cwd=home,timeout=2,stderr=subprocess.PIPE)
        assert other.returncode==2
    time.sleep(.12)
    with running(home) as (restored,_):
        assert restored.get("counter")==b"3000"
        assert restored.get("brief") is None
        assert restored.get("unsaved") is None
        assert restored.get("max")==large
        assert restored.get(b"x\xff")==b"\0\xff"
    snapshot=pathlib.Path(home)/"db.bkv"
    snapshot.write_bytes(snapshot.read_bytes()[:-3])
    bad=subprocess.run([server,"serve","-p",str(port()),"--snapshot","db.bkv"],cwd=home,timeout=3,stderr=subprocess.PIPE)
    assert bad.returncode==2
    print("Snapshot locking, restart, expiration and truncation checks passed")
