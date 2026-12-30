"""Check restart from a just-acknowledged entry, incomplete tails and group commits."""

import signal
import tempfile
from concurrent.futures import ThreadPoolExecutor

from cluster import Group
from quorum_recovery import state


def run(g):
    for i in range(3):
        g.start(i)
    first = g.leader()
    client = g.clients[first]
    offline = next(i for i in g.nodes if i != first)
    g.kill(offline)
    assert client.set("early", "durable")
    # Freeze both processes before inspecting their files. Do not wait
    # for an idle heartbeat to checkpoint the commit watermark.
    for proc in g.nodes.values():
        proc.send_signal(signal.SIGSTOP)
    entries = [state(g, n) for n in g.nodes]
    assert entries[0]["last"] == entries[1]["last"]
    index = entries[0]["last"]
    assert entries[0]["entries"][index] == entries[1]["entries"][index]
    assert b"durable" in entries[0]["entries"][index]
    for i in list(g.nodes):
        g.kill(i)
    for i in range(3):
        g.start(i)
    lead = g.leader(24)
    assert g.clients[lead].get("early") == b"durable"
    c = g.clients[lead]
    before = g.info(lead)["commit_index"]

    def writer(i):
        out = []
        for n in range(16):
            out.append(c.incr("sequence"))
            assert c.mset({f"k{i}": n, "last": i})
            assert int(c.get(f"k{i}")) == n
        return out

    with ThreadPoolExecutor(8) as pool:
        values = sorted(n for series in pool.map(writer, range(8)) for n in series)
    assert values == list(range(1, 129))
    after = g.info(lead)["commit_index"]
    assert 0 < after - before <= 256
    print("256 confirmed writes occupied", after - before, "log entries")
    g.kill(lead)
    replacement = g.leader(25)
    assert g.clients[replacement].get("sequence") == b"128"
    for i in range(8):
        assert g.clients[replacement].get(f"k{i}") == b"15"
    for i in list(g.nodes):
        g.kill(i)
    path = g.path(lead) / "quorum" / "state"
    intact = path.read_bytes()
    for damaged in (intact[:-1], intact[:16], intact + b"\x10\x00"):
        path.write_bytes(damaged)
        g.start(lead)
        assert g.nodes[lead].wait(5) != 0
        g.kill(lead)
        assert path.read_bytes() == damaged
    path.write_bytes(intact)
    print(
        "Immediate restart, grouped counters, leader replacement and truncated journal checks passed"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        group = Group(folder)
        try:
            run(group)
        finally:
            group.close()
