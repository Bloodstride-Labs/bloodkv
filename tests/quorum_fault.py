"""Force one ambiguous append and a divergent, uncommitted leader suffix."""

import tempfile

import redis
from cluster import Group
from quorum_recovery import caught, checked_bytes, state


def fault(g):
    for i in range(3):
        g.start(i)
    leader = g.leader()
    c = g.clients[leader]
    assert c.set("confirmed", "keep")
    committed = state(g, leader)["committed"]
    peer, offline = sorted(set(g.nodes) - {leader})
    for i in (peer, offline):
        caught(g, i, committed)
    g.kill(offline)
    # Force the remaining follower's next durable write to fail. The
    # single-node append on the original leader cannot constitute a commit.
    obstruction = g.path(peer) / "quorum" / ".pending"
    obstruction.mkdir()
    try:
        c.set("minority", "unconfirmed")
    except redis.ResponseError as e:
        assert "outcome unknown" in str(e), e
    else:
        raise AssertionError("accepted an unsynchronized mutation")
    assert state(g, leader)["committed"] == committed
    assert state(g, leader)["last"] == committed + 1
    assert g.nodes[peer].wait(5) != 0
    g.kill(peer)
    g.kill(leader)
    obstruction.rmdir()
    g.start(peer)
    g.start(offline)
    replacement = g.leader(timeout=25)
    assert g.clients[replacement].get("confirmed") == b"keep"
    assert g.clients[replacement].get("minority") is None
    assert g.clients[replacement].set("replacement", "valid")
    newest = state(g, replacement)["committed"]
    g.start(leader)
    caught(g, leader, newest)
    for idx in [committed + 1, newest]:
        record = f"log-{idx}"
        assert checked_bytes(g.path(leader) / "quorum" / record) == checked_bytes(
            g.path(replacement) / "quorum" / record
        )
    assert g.routed("GET", "replacement") == b"valid"
    assert g.routed("GET", "minority") == b"(nil)"
    print(
        "Disk failure did not acknowledge a minority write. Rejoined voter replaced its divergent suffix."
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as home:
        g = Group(home)
        try:
            fault(g)
        finally:
            g.close()
