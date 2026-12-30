"""Crash recovery, password isolation and atomic writes in disposable stores."""
import contextlib
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time
import redis

root = Path(__file__).resolve().parents[1]
binary = root / "out/bloodkv"
cli = root / "out/bloodkv-cli"

def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]

def command(p, auth):
    flags = ["--password-file", "password"] if auth else []
    return [binary, "serve", "-p", str(p), "--snapshot", "db.bkv", *flags]

@contextlib.contextmanager
def serve(home, secret=None):
    p = port()
    proc = subprocess.Popen(command(p, bool(secret)), cwd=home)
    db = redis.Redis(host="127.0.0.1", port=p, socket_timeout=5, password=secret)
    try:
        for _ in range(100):
            if proc.poll() is not None:
                raise RuntimeError("early exit")
            try:
                if db.ping():
                    break
            except redis.ConnectionError:
                time.sleep(.02)
        else:
            raise RuntimeError("startup failed")
        yield db, proc, p
    finally:
        db.close()
        if proc.poll() is None:
            proc.terminate()
        proc.wait(5)

def reject_start(home, auth=False):
    result = subprocess.run(command(port(),auth),cwd=home,timeout=4,capture_output=True)
    assert result.returncode == 2

def must_reject(call):
    try:
        call()
    except (redis.ResponseError, redis.AuthenticationError):
        return
    raise AssertionError("accepted invalid operation")

with tempfile.TemporaryDirectory() as folder:
    home = Path(folder)
    password = home/"password"
    secret = secrets.token_hex(24)
    password.write_text(secret+"\n")
    password.chmod(0o644)
    reject_start(home, True)
    password.chmod(0o600)
    snap = home/"db.bkv"
    snap.write_bytes(b"BKV1\n*3\r\n$3\r\nold\r\n$3\r\nyes\r\n$1\r\n0\r\nEND\n")
    with serve(home,secret) as (db, proc, p):
        assert db.get("old")==b"yes"
        with redis.Redis(host="127.0.0.1",port=p,socket_timeout=2) as other:
            must_reject(lambda:other.get("old"))
            must_reject(lambda:other.set("old","changed"))
            must_reject(lambda:other.execute_command("AUTH","invalid"))
        assert subprocess.check_output([cli,"-p",str(p),"--password-file","password","GET","old"],cwd=home)==b"yes\n"
        assert db.execute_command("MSET",b"a\0",b"b\xff","shared","first","shared","last")
        assert db.mget([b"a\0","shared"])==[b"b\xff",b"last"]
        assert not db.msetnx({"shared":"replace","new":"create"})
        assert db.mget(["shared","new"])==[b"last",None]
        must_reject(lambda:db.execute_command("MSET","shared","overwrite","missing"))
        assert db.get("shared")==b"last"
        assert db.execute_command("GETDEL","old")==b"yes" and db.get("old") is None
        assert db.save()
        assert secret.encode() not in snap.read_bytes()
        assert snap.read_bytes().startswith(b"BKV2\n")
        assert db.set("extra","after")
        proc.kill()
        proc.wait(4)
    with serve(home,secret) as (db,_,_):
        assert db.get("extra") is None
        assert db.get("shared")==b"last"
        assert db.get(b"a\0")==b"b\xff"
    before=snap.read_bytes()
    assert b"last" in before
    snap.write_bytes(before.replace(b"last",b"lost",1))
    reject_start(home,True)
    print("Authentication, batch behavior, v1 migration, forced restart and payload corruption passed")

with tempfile.TemporaryDirectory() as folder:
    home=Path(folder)
    with serve(home) as (db,_,_):
        block=b"x"*524288
        for n in range(63):
            assert db.set(str(n),block)
        assert db.set("guard","before",ex=180)
        must_reject(lambda:db.mset({"guard":"after","overflow":block}))
        assert db.get("guard")==b"before" and db.ttl("guard")>0
        assert db.get("overflow") is None
        assert db.mset({"overflow":block,"0":b""})
        assert db.get("overflow")==block and db.get("0")==b""
        assert db.save()
        previous=(home/"db.bkv").read_bytes()
        (home/"db.bkv.pending").mkdir()
        must_reject(db.save)
        assert (home/"db.bkv").read_bytes()==previous
    with serve(home) as (db,_,_):
        assert db.get("62")==block and db.get("overflow")==block
    print("Capacity rejection, replacement, TTL preservation and failed snapshot rollback passed")
