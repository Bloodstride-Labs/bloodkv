"""Run inside a NEW, empty network namespace on a disposable Linux test VM."""

import argparse
import json
import os
import secrets
import subprocess
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from tls import cli, keys, server


def shell(*argv):
    return subprocess.check_output(argv, timeout=10, text=True)


def ip(*args):
    return shell("ip", *args)


def inside(handle, *args):
    return ["nsenter", "-t", str(handle.pid), "-n", *args]


def stop(p):
    if p.poll() is None:
        p.kill()
    p.wait(5)


def eventually(fn, timeout=18):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if fn():
            return
        time.sleep(0.12)
    raise TimeoutError("cluster did not converge")


def check(hold):
    if os.getuid() != 0 or [obj["ifname"] for obj in json.loads(ip("-j", "link"))] != [
        "lo"
    ]:
        raise RuntimeError(
            "run under sudo unshare -n with no external network interfaces"
        )
    ip("link", "set", "lo", "up")
    ip("link", "add", "testbr", "type", "bridge")
    ip("addr", "add", "192.0.2.1/24", "dev", "testbr")
    ip("link", "set", "testbr", "up")
    with tempfile.TemporaryDirectory() as temp, ExitStack() as procs:
        home = Path(temp)
        keys(home)
        (home / "peer").write_text(secrets.token_hex(32))
        (home / "peer").chmod(0o600)
        hosts = [f"192.0.2.{i}" for i in (10, 11, 12)]
        cfg = home / "members.json"
        cfg.write_text(
            json.dumps(
                {
                    "group": secrets.token_hex(16),
                    "voters": [
                        {"name": "localhost", "host": host, "port": 6380}
                        for host in hosts
                    ],
                }
            )
        )
        handles = []
        for n, host in enumerate(hosts):
            handle = subprocess.Popen(["unshare", "-n", "sleep", str(240 + 2 * hold)])
            procs.callback(stop, handle)
            handles.append(handle)
            outer = f"veth{n}"
            inner = f"db{n}"
            eventually(
                lambda handle=handle: (
                    os.readlink(f"/proc/{handle.pid}/ns/net")
                    != os.readlink("/proc/self/ns/net")
                )
            )
            ip("link", "add", outer, "type", "veth", "peer", "name", inner)
            ip("link", "set", inner, "netns", str(handle.pid))
            ip("link", "set", outer, "master", "testbr")
            ip("link", "set", outer, "up")
            shell(*inside(handle, "ip", "link", "set", "lo", "up"))
            shell(*inside(handle, "ip", "addr", "add", host + "/24", "dev", inner))
            shell(*inside(handle, "ip", "link", "set", inner, "up"))
            directory = home / f"node-{n}"
            directory.mkdir(mode=0o700)
            subprocess.run(
                [server, "init-cluster", cfg, str(n + 1)], cwd=directory, check=True
            )
            args = [
                server,
                "serve",
                "--cluster",
                cfg,
                "--node",
                str(n + 1),
                "--peer-key-file",
                home / "peer",
                "--password-file",
                home / "password",
                "--tls-cert",
                home / "localhost.crt",
                "--tls-key",
                home / "localhost.key",
                "--peer-ca",
                home / "localhost.crt",
            ]
            proc = subprocess.Popen(inside(handle, *args), cwd=directory)
            procs.callback(stop, proc)
        common = [
            "--password-file",
            home / "password",
            "--tls-ca",
            home / "localhost.crt",
        ]

        def direct(n, *cmd):
            return subprocess.run(
                inside(handles[n], cli, "--host", hosts[n], *common, *cmd),
                capture_output=True,
                timeout=7,
                text=True,
                check=False,
            )

        def routed(*cmd):
            return shell(cli, "--cluster", cfg, *common, *cmd).strip()

        def leader():
            return [
                i
                for i in range(3)
                if "role:master" in direct(i, "INFO", "replication").stdout
            ]

        eventually(lambda: len(leader()) == 1)
        first = leader()[0]
        assert routed("SET", "ledger", "before") == "OK"
        begin = time.monotonic()
        ip("link", "set", f"veth{first}", "down")
        # This process is alive and reachable from within the isolated
        # network. It must obtain a new majority before reads or writes.
        try:
            assert direct(first, "SET", "ledger", "isolated").returncode != 0
            assert direct(first, "GET", "ledger").returncode != 0
            eventually(lambda: len(leader()) == 1 and first not in leader())
            new = leader()[0]
            assert routed("GET", "ledger") == "before"
            assert routed("SET", "ledger", "survived") == "OK"
            print(
                "Partition elected",
                new + 1,
                "instead of",
                first + 1,
                "in",
                round(time.monotonic() - begin, 2),
                "seconds",
                flush=True,
            )
        finally:
            ip("link", "set", f"veth{first}", "up")
        eventually(
            lambda: (
                f"leader_id:{new + 1}" in direct(first, "INFO", "replication").stdout
            )
        )
        assert routed("GET", "ledger") == "survived"
        assert direct(first, "SET", "ledger", "late").returncode != 0
        assert routed("GET", "ledger") == "survived"
        print(
            "Live minority rejected reads and writes. Reconnected voter followed the new leader."
        )

        for inbound in (False, True):
            first = leader()[0]
            others = set(range(3)) - {first}
            expected = routed("GET", "ledger")
            assert direct(first, "GET", "ledger").stdout.strip() == expected
            dropped = []
            try:
                # Blackhole only one direction of peer traffic. Client
                # access within each isolated namespace remains available.
                for other in others:
                    src, dst = (other, first) if inbound else (first, other)
                    route = ("blackhole", hosts[dst] + "/32")
                    shell(*inside(handles[src], "ip", "route", "add", *route))
                    dropped.append((src, route))
                assert direct(first, "GET", "ledger").returncode != 0
                eventually(
                    lambda first=first: len(leader()) == 1 and first not in leader(), 35
                )
                current = leader()[0]
                assert direct(current, "GET", "ledger").stdout.strip() == expected
                end = time.monotonic() + hold
                writes = 0
                while time.monotonic() < end or writes < 2:
                    expected = f"ledger-{inbound}-{writes}"
                    reply = direct(current, "SET", "ledger", expected)
                    assert reply.returncode == 0 and reply.stdout.strip() == "OK", reply
                    assert direct(current, "GET", "ledger").stdout.strip() == expected
                    assert direct(first, "GET", "ledger").returncode != 0
                    assert direct(first, "SET", "ledger", "stale").returncode != 0
                    writes += 1
                    time.sleep(0.15)
            finally:
                for src, route in dropped:
                    shell(*inside(handles[src], "ip", "route", "del", *route))
            eventually(
                lambda current=current: all(
                    f"leader_id:{current + 1}"
                    in direct(i, "INFO", "replication").stdout
                    for i in range(3)
                ),
                30,
            )
            assert routed("GET", "ledger") == expected
            print(
                "One-way isolation",
                "inbound" if inbound else "outbound",
                "verified writes",
                writes,
                "minority fenced and rejoined",
                flush=True,
            )


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--hold", type=int, default=3)
    opts = args.parse_args()
    if not 1 <= opts.hold <= 1800:
        args.error("hold a partition for 1 to 1800 seconds")
    check(opts.hold)
