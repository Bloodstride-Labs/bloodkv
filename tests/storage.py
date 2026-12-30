"""Run as an ordinary user in a private directory on a 2 MiB disposable tmpfs."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import redis

assert os.getuid()!=0 and Path.cwd().name.startswith("bkv-full-")
assert os.statvfs(".").f_blocks*os.statvfs(".").f_frsize<=2*1024*1024
binary = sys.argv[1]
with socket.socket() as pick:
    pick.bind(("127.0.0.1",0))
    port=pick.getsockname()[1]
cmd=[binary,"serve","--snapshot","db","--port",str(port)]
client=redis.Redis(host="127.0.0.1",port=port,socket_timeout=4)

def start():
    proc=subprocess.Popen(cmd)
    try:
        for _ in range(100):
            if proc.poll() is not None:
                raise RuntimeError("startup failed")
            try:
                if client.ping():
                    return proc
            except redis.ConnectionError:
                time.sleep(.02)
        raise TimeoutError()
    except BaseException:
        proc.kill()
        proc.wait()
        raise

def assert_denied():
    try:
        client.save()
    except redis.ResponseError:
        return
    raise AssertionError("SAVE unexpectedly succeeded")

server=start()
try:
    assert client.set("old","saved") and client.save()
    previous=Path("db").read_bytes()
    client.set("old","pending")
    os.chmod(".",0o500)
    try:
        assert_denied()
        assert Path("db").read_bytes()==previous
    finally:
        os.chmod(".",0o700)
    for i in range(5):
        client.set(str(i),b"x"*524288)
    assert_denied()
    assert Path("db").read_bytes()==previous
    server.kill()
    server.wait(5)
    client.connection_pool.disconnect()
    server=start()
    assert client.get("old")==b"saved" and client.dbsize()==1
    print("Read-only directory and full tmpfs preserved the last valid snapshot")
finally:
    server.terminate()
    server.wait(5)
    client.close()
