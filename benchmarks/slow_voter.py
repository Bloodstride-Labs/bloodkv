"""Test a real TCP-only quorum with one delayed voter in a private network."""

import argparse
import json
import os
import statistics
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from network_reads import Network, inside, ip, load_target, shell


def main(engine):
    if (
        not __debug__
        or os.getuid() != 0
        or [s["ifname"] for s in json.loads(ip("-j", "link"))] != ["lo"]
    ):
        raise RuntimeError("use sudo unshare -n on a disposable test VM")
    ip("link", "set", "lo", "up")
    ip("link", "add", "labbr", "type", "bridge")
    ip("addr", "add", "192.0.2.1/24", "dev", "labbr")
    ip("link", "set", "labbr", "up")
    with ExitStack() as resources:
        net = Network(resources, 0)
        home = resources.enter_context(tempfile.TemporaryDirectory())
        c, records, _, pids = resources.enter_context(
            load_target(
                home, str(Path(engine).resolve()), True, None, [], tcp=True, network=net
            )
        )
        net.check(pids)
        key, expected = records[0]
        assert c.get(key) == expected
        start = c.info("replication")
        slow = start["last_rpc_voter"] - 1
        leader = start["cluster_node"] - 1
        assert slow != leader and 0 <= slow < 3
        other = 3 - leader - slow
        handle = net.handles[slow]
        interface = f"voter0x{slow}"
        shell(
            *inside(
                handle,
                "tc",
                "qdisc",
                "add",
                "dev",
                interface,
                "root",
                "netem",
                "delay",
                "20ms",
            )
        )
        samples = []
        try:
            for i in range(80):
                begin = time.monotonic_ns()
                assert c.get(key) == expected
                samples.append((time.monotonic_ns() - begin) / 1e6)
                if i < 10 and c.info("replication")["last_rpc_voter"] == other + 1:
                    break
            switched = len(samples)
            assert switched <= 10
            for _ in range(100):
                begin = time.monotonic_ns()
                assert c.get(key) == expected
                samples.append((time.monotonic_ns() - begin) / 1e6)
            after = c.info("replication")
            assert after["last_rpc_voter"] == other + 1
            assert after["rpc_read_checks"] - start["rpc_read_checks"] == len(samples)
            assert (
                after["local_read_checks"] == 0
                and after["raft_term"] == start["raft_term"]
            )
            print(
                "Switched after",
                switched,
                "reads. First ms",
                round(samples[0], 3),
                "subsequent median ms",
                round(statistics.median(samples[switched:]), 3),
            )
        finally:
            shell(*inside(handle, "tc", "qdisc", "del", "dev", interface, "root"))
        assert c.set(key, "changed")
        assert c.get(key) == b"changed"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("engine")
    main(parser.parse_args().engine)
