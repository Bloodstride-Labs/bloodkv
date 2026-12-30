"""Local voters keep TLS and still accept remote TCP peers."""

import os
import signal
import socket
import ssl
import tempfile
from contextlib import ExitStack

from cluster import Group, refused


def address(port):
    return f"\x00bloodkv-v1-{port}"


def verify_auxiliary(g):
    lead = g.leader()
    db = g.clients[lead]
    assert db.set("transport", b"confirmed")
    assert all(db.get("transport") == b"confirmed" for _ in range(100))
    assert db.info("replication")["local_read_checks"] >= 1
    # Leave the auxiliary path reserved for authenticated voters. A
    # client must not be able to use it for ordinary commands.
    ctx = ssl.create_default_context(cafile=str(g.home / "localhost.crt"))
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as local:
        local.settimeout(3)
        local.connect(address(g.ports[lead]))
        with ctx.wrap_socket(local, server_hostname="localhost") as tls:
            tls.sendall(b"*1\r\n$4\r\nPING\r\n")
            assert tls.recv(100) == b""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as local:
        local.settimeout(3)
        local.connect(address(g.ports[lead]))
        with ctx.wrap_socket(local, server_hostname="localhost") as tls:
            tls.sendall(b"*2\r\n$8\r\nBKV.RAFT\r\n$3\r\nbad\r\n")
            assert tls.recv(256).startswith(b"-NOAUTH")

    # Each live edge originating at this leader must use the local
    # authenticated stream, independently of the TCP client connection.
    def connections():
        with open("/proc/net/unix", encoding="utf8") as f:
            return {
                parts[7]
                for line in f
                if len(parts := line.split()) >= 8 and parts[5] == "03"
            }

    assert all(
        "@bloodkv-v1-" + str(port) in connections()
        for i, port in enumerate(g.ports)
        if i != lead
    )
    assert db.get("transport") == b"confirmed"


def slow_reader(g):
    # Force a TLS write retry while the original value is replaced.
    # Every response must retain its framing and correspond to one full value.
    leader = g.leader(timeout=25)
    c = g.clients[leader]
    first = bytes(range(256)) * 768
    second = bytes(reversed(range(256))) * 768
    assert c.set("large", first)
    ctx = ssl.create_default_context(cafile=str(g.home / "localhost.crt"))
    with socket.socket() as raw:
        raw.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16384)
        raw.settimeout(12)
        raw.connect(("127.0.0.1", g.ports[leader]))
        with ctx.wrap_socket(raw, server_hostname="localhost") as tls:
            reader = tls.makefile("rb")
            secret = g.secret.encode()
            tls.sendall(b"*2\r\n$4\r\nAUTH\r\n$%d\r\n" % len(secret) + secret + b"\r\n")
            assert reader.readline() == b"+OK\r\n"
            cmd = b"*2\r\n$3\r\nGET\r\n$5\r\nlarge\r\n"
            for _ in range(48):
                tls.sendall(cmd)
            assert reader.peek(1).startswith(b"$")
            assert c.set("large", second)
            seen_new = False
            for i in range(48):
                assert reader.readline() == b"$%d\r\n" % len(first)
                value = reader.read(len(first))
                assert reader.read(2) == b"\r\n"
                if value == second:
                    assert i > 0
                    seen_new = True
                else:
                    assert value == first and not seen_new
            tls.sendall(cmd)
            assert reader.readline() == b"$%d\r\n" % len(first)
            assert reader.read(len(first) + 2) == second + b"\r\n"
            reader.close()
    print("Stalled TLS client retained intact responses across replacement", flush=True)


def verify_revoke(g):
    leader = g.leader()
    peer, other = sorted(set(g.nodes) - {leader})
    c = g.clients[leader]
    assert c.set("order", b"before")
    g.kill(other)
    for _ in range(60):
        assert c.get("order") == b"before"
    previous = g.info(leader)["local_read_checks"]
    assert previous > 0
    for _ in range(120):
        assert c.get("order") == b"before"
    assert g.info(leader)["local_read_checks"] > previous
    # A process-associated record lock survives SIGSTOP. The leader
    # must check live scheduling state separately before reading it.
    g.nodes[peer].send_signal(signal.SIGSTOP)
    assert os.waitpid(g.nodes[peer].pid, os.WUNTRACED)[0] == g.nodes[peer].pid
    try:
        refused(lambda: c.get("order"))
        refused(lambda: c.set("order", "bad"))
    finally:
        g.nodes[peer].send_signal(signal.SIGCONT)
    g.start(other)
    replacement = g.leader(timeout=30)
    assert g.clients[replacement].get("order") == b"before"
    assert g.clients[replacement].set("order", "after")
    for _ in range(200):
        assert g.clients[replacement].get("order") == b"after"
    # A closed process must not leave its state behind for any reader.
    for n in set(g.nodes) - {replacement}:
        g.kill(n)
    refused(lambda: g.clients[replacement].get("order"))


def verify_fallback():
    with tempfile.TemporaryDirectory() as home, ExitStack() as stack:
        g = Group(home)
        stack.callback(g.close)
        # Bound without listen. A connection attempt must fall back to TCP.
        for port in g.ports:
            s = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
            s.bind(address(port))
        for i in range(3):
            g.start(i)
        first = g.leader(timeout=25)
        assert g.clients[first].set("tcp", "alive")
        for _ in range(20):
            assert g.clients[first].get("tcp") == b"alive"
        assert g.info(first)["local_read_checks"] == 0
        g.kill(first)
        assert g.clients[g.leader(timeout=25)].get("tcp") == b"alive"


def verify_explicit_tcp():
    with tempfile.TemporaryDirectory() as home:
        g = Group(home, server_args=("--peer-tcp",))
        try:
            for i in range(3):
                g.start(i)
            db = g.clients[g.leader(timeout=25)]
            assert db.set("wire", b"tcp")
            for _ in range(100):
                assert db.get("wire") == b"tcp"
            assert db.info("replication")["local_read_checks"] == 0
            for port in g.ports:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.bind(address(port))
        finally:
            g.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as home:
        g = Group(home)
        try:
            for i in range(3):
                g.start(i)
            verify_auxiliary(g)
            slow_reader(g)
            verify_revoke(g)
        finally:
            g.close()
    verify_fallback()
    verify_explicit_tcp()
    print("Peer TLS, credential gating, TCP fallback and election verified")
