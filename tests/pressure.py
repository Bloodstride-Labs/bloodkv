"""Exercise backpressure with incomplete requests and intentionally slow local readers."""
from pathlib import Path
import contextlib
import socket
import subprocess
import tempfile
import time

import redis

server=Path(__file__).resolve().parents[1]/"out/bloodkv"
with tempfile.TemporaryDirectory() as home:
    with socket.socket() as pick:
        pick.bind(("127.0.0.1",0))
        port=pick.getsockname()[1]
    proc=subprocess.Popen([server,"serve","-p",str(port)],cwd=home)
    client=redis.Redis(host="127.0.0.1",port=port,socket_timeout=3)
    try:
        for _ in range(100):
            if proc.poll() is not None:
                raise RuntimeError("early exit")
            try:
                if client.ping():
                    break
            except redis.ConnectionError:
                time.sleep(.02)
        else:
            raise TimeoutError()
        payload=b"a" * 524288
        assert client.set("big",payload)
        def rss():
            line=next(s for s in Path(f"/proc/{proc.pid}/status").read_text().splitlines() if s.startswith("VmRSS:"))
            return int(line.split()[1])
        with contextlib.ExitStack() as stack:
            readers=[]
            for _ in range(28):
                s=stack.enter_context(socket.socket())
                s.settimeout(2)
                s.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,4096)
                s.connect(("127.0.0.1",port))
                s.sendall(b"*2\r\n$3\r\nGET\r\n$3\r\nbig\r\n"*7)
                readers.append(s)
            for i in range(50):
                assert client.incr("hits")==i+1
            time.sleep(.1)
            assert client.get("hits")==b"50"
            print("Slow-reader RSS in KiB",rss(),flush=True)
            assert rss()<131072
        time.sleep(.1)
        assert client.get("big")==payload
        with contextlib.ExitStack() as stack:
            partials=[]
            for _ in range(42):
                s=stack.enter_context(socket.create_connection(("127.0.0.1",port),timeout=2))
                with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                    s.sendall(b"*3\r\n$3\r\nSET\r\n$4\r\nhold\r\n$524288\r\n"+payload[:450000])
                partials.append(s)
                time.sleep(.005)
            assert client.ping()
            assert client.get("hold") is None
            print("Partial-frame RSS in KiB",rss(),flush=True)
            assert rss()<131072
        time.sleep(.1)
        assert client.get("big")==payload and client.get("hits")==b"50"
        print("Healthy client survived slow readers and partial-frame pressure")
    finally:
        proc.terminate()
        proc.wait(5)
        client.close()
