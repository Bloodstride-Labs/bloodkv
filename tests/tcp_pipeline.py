"""TCP-only read fences for contiguous, split, mixed and interrupted requests."""

import socket
import ssl
import tempfile
from concurrent.futures import ThreadPoolExecutor

from cluster import Group


def frame(*args):
    return b"*%d\r\n" % len(args) + b"".join(
        b"$%d\r\n" % len(v) + v + b"\r\n" for v in args
    )


def wire(c, group, key):
    leader = c.info("replication")["cluster_node"] - 1
    ctx = ssl.create_default_context(cafile=str(group.home / "localhost.crt"))
    with (
        socket.create_connection(("127.0.0.1", group.ports[leader]), timeout=12) as raw,
        ctx.wrap_socket(raw, server_hostname="localhost") as tls,
        tls.makefile("rb") as reader,
    ):
        tls.sendall(frame(b"AUTH", group.secret.encode()))
        assert reader.readline() == b"+OK\r\n"
        get = frame(b"gEt", key)
        assert c.set(key, b"before")
        begin = c.info("replication")
        tls.sendall(get * 5 + get[:-1])
        assert reader.read(5 * 12) == b"$6\r\nbefore\r\n" * 5
        assert c.set(key, b"after")
        tls.sendall(get[-1:] + get * 3)
        assert reader.read(4 * 11) == b"$5\r\nafter\r\n" * 4
        obs = c.info("replication")
        assert obs["rpc_read_checks"] - begin["rpc_read_checks"] == 2
        assert obs["pipeline_gets"] - begin["pipeline_gets"] == 9
        assert obs["local_read_checks"] == 0
        tls.sendall(
            get * 2
            + frame(b"SET", key, b"latest")
            + get * 2
            + frame(b"DEL", key)
            + get * 2
        )
        replies = (
            b"$5\r\nafter\r\n" * 2
            + b"+OK\r\n"
            + b"$6\r\nlatest\r\n" * 2
            + b":1\r\n"
            + b"$-1\r\n" * 2
        )
        assert reader.read(len(replies)) == replies
        # A trailing partial request did not arrive before the last barrier.
        assert c.set(key, b"last")
        tls.sendall(get * 3 + get[:-2])
        assert reader.read(30) == b"$4\r\nlast\r\n" * 3
        for i in set(group.nodes) - {leader}:
            group.kill(i)
        tls.sendall(get[-2:] + get * 7)
        for _ in range(8):
            assert reader.readline().startswith(b"-CLUSTERDOWN")
        print(
            "TCP split frames, mixed writes, binary keys, misses and minority refusal passed",
            flush=True,
        )


def verify(group):
    for i in range(3):
        group.start(i)
    lead = group.leader(timeout=30)
    c = group.clients[lead]
    assert c.ping()
    key = b"\x00k\xff\r\n"
    assert c.set(key, b"visible")
    before = c.info("replication")
    with c.pipeline(transaction=False) as batch:
        for _ in range(1100):
            batch.get(key)
        assert batch.execute() == [b"visible"] * 1100
    after = c.info("replication")
    assert 3 <= after["rpc_read_checks"] - before["rpc_read_checks"] <= 12
    assert after["local_read_checks"] == 0

    def read(i):
        for _ in range(10):
            with c.pipeline(transaction=False) as batch:
                batch.get(key).get(b"absent").get(key)
                assert batch.execute() == [b"visible", None, b"visible"]

    with ThreadPoolExecutor(12) as pool:
        list(pool.map(read, range(12)))
    print(
        "More than two admission windows, pipelined reads on 12 clients passed",
        flush=True,
    )
    wire(c, group, key)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as home:
        group = Group(home, server_args=("--peer-tcp",))
        try:
            verify(group)
        finally:
            group.close()
