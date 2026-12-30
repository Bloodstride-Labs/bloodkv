"""Verify timer, signal and snapshot failure behavior using temporary data."""
import contextlib
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time
import redis

binary=Path(__file__).resolve().parents[1]/"out/bloodkv"

def wait(check):
    for _ in range(100):
        if check():
            return
        time.sleep(.05)
    raise TimeoutError("condition not satisfied")

@contextlib.contextmanager
def running(home, seconds):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    process=subprocess.Popen([binary,"serve","--snapshot","store","--save-every",str(seconds),
                              "-p",str(port)],cwd=home)
    db=redis.Redis(host="127.0.0.1",port=port,socket_timeout=5)
    def ready():
        assert process.poll() is None
        try:
            return db.ping()
        except redis.ConnectionError:
            return False
    try:
        wait(ready)
        yield process,db
    finally:
        db.close()
        if process.poll() is None:
            process.kill()
        process.wait(5)

def saved(db):
    value=db.execute_command("LASTSAVE")
    return 0 if value is None else int(value.timestamp())

with tempfile.TemporaryDirectory() as folder:
    home=Path(folder)
    file=home/"store"
    with running(home,1) as (proc,db):
        assert saved(db)==0
        assert db.mset({"x":"one","y":"two"})
        wait(lambda: saved(db)>0)
        original=file.read_bytes()
        changed=file.stat().st_mtime_ns
        time.sleep(1.2)
        assert file.stat().st_mtime_ns==changed
        proc.kill()
        proc.wait(3)
    with running(home,3600) as (proc,db):
        assert db.mget("x","y")==[b"one",b"two"]
        assert db.delete("x")==1
        assert db.set("y","three")
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(5)==0
    with running(home,3600) as (proc,db):
        assert db.mget("x","y")==[None,b"three"]
        assert db.set("y","four")
        proc.send_signal(signal.SIGINT)
        assert proc.wait(5)==0
    saved_data=file.read_bytes()
    assert saved_data!=original
    pending=home/"store.pending"
    pending.mkdir()
    with running(home,3600) as (proc,db):
        assert db.get("y")==b"four"
        assert db.set("y","unsaved")
        proc.terminate()
        assert proc.wait(5)==1
    assert file.read_bytes()==saved_data
    with running(home,1) as (proc,db):
        assert db.get("y")==b"four"
        assert db.set("y","retry")
        time.sleep(1.3)
        assert saved(db)==0
        pending.rmdir()
        wait(lambda: saved(db)>0)
        proc.terminate()
        assert proc.wait(5)==0
    with running(home,1) as (proc,db):
        assert db.get("y")==b"retry"
    result=subprocess.run([binary,"serve","--save-every","1"],timeout=2,cwd=home,stderr=subprocess.PIPE)
    assert result.returncode==2
    print("Scheduled saves, clean intervals, retry, signal flush and failed shutdown passed")
