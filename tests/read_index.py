"""A warmed connection must obtain a new, live vote for each GET."""

import concurrent.futures
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path

import redis
from cluster import Group, refused
from tls import client, server


def verify(g):
    for n in range(3):
        g.start(n)
    lead = g.leader()
    c = g.clients[lead]
    key = b"a\x00\xff\r\nb"
    payload = bytes(range(256)) * 256
    assert c.set(key, payload)
    for _ in range(50):
        assert c.get(key) == payload
    assert c.get(b"missing") is None
    assert c.set(b"brief", b"ttl", px=300)
    assert c.get(b"brief") == b"ttl"
    time.sleep(0.33)
    assert c.get(b"brief") is None
    with c.pipeline(transaction=False) as p:
        p.get(key).set(key, b"changed").get(key)
        assert p.execute() == [payload, True, b"changed"]
    other = client(g.home, g.ports[lead], "bad-password")
    try:
        try:
            other.get(key)
        except redis.AuthenticationError:
            pass
        except redis.ResponseError as err:
            assert "WRONGPASS" in str(err)
        else:
            raise AssertionError("unauthenticated request succeeded")
    finally:
        other.close()
    assert c.get(key) == b"changed"
    others = sorted(set(g.nodes) - {lead})
    for n in others:
        g.nodes[n].send_signal(signal.SIGSTOP)
        assert os.waitpid(g.nodes[n].pid, os.WUNTRACED)[0] == g.nodes[n].pid
    try:
        # The previous read just succeeded. Neither follower can answer now.
        # Failure may take a socket timeout. A cached answer would return early.
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            request = pool.submit(refused, lambda: c.get(key))
            request.result(timeout=10)
    finally:
        for n in others:
            g.nodes[n].send_signal(signal.SIGCONT)
    lead = g.leader(timeout=25)
    assert g.clients[lead].get(key) == b"changed"
    for _ in range(25):
        assert g.clients[lead].get(key) == b"changed"
    g.nodes[lead].send_signal(signal.SIGSTOP)
    try:
        new = g.leader(timeout=25, ignore=(lead,))
        assert g.clients[new].set(key, b"promoted")
    finally:
        g.nodes[lead].send_signal(signal.SIGCONT)
    # The surviving client connection to the old leader must not serve
    # its pre-pause value. Its first post-pause command is a GET.
    refused(lambda: g.clients[lead].get(key))
    assert g.clients[new].get(key) == b"promoted"
    print("Fresh vote, stale leader, binary values, pipelining and expiry passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        for value in ["0", "501", "-1", "nonsense", "1"]:  # cluster-only option
            r = subprocess.run(
                [server, "serve", "--read-spin-us", value],
                cwd=tmp,
                timeout=4,
                capture_output=True,
                check=False,
            )
            assert r.returncode == 2
    for mode in ((), ("--read-spin-us", "400"), ("--read-spin-us", "0")):
        with tempfile.TemporaryDirectory() as tmp:
            g = Group(Path(tmp), server_args=mode)
            try:
                verify(g)
            finally:
                g.close()
