"""Exercise durable quorum behavior with three TLS servers and independent stores."""

import contextlib
import json
import secrets
import signal
import subprocess
import tempfile
import time
from pathlib import Path

import redis
from tls import cli, client, keys, port, server


class Group:
    def __init__(self, home, *, server_args=(), network=None):
        self.network = network
        self.server_args = server_args
        self.home = Path(home)
        self.secret = keys(self.home, network.hosts if network else ())
        self.peer = self.home / "peer"
        self.peer.write_text(secrets.token_hex(32))
        self.peer.chmod(0o600)
        ports = set()
        while len(ports) < 3:
            ports.add(port())
        self.ports = network.ports if network else sorted(ports)
        self.config = self.home / "members.json"
        self.config.write_text(
            json.dumps(
                {
                    "group": secrets.token_hex(16),
                    "voters": [
                        {
                            "host": network.hosts[i] if network else "127.0.0.1",
                            "port": p,
                            "name": "localhost",
                        }
                        for i, p in enumerate(self.ports)
                    ],
                }
            )
        )
        self.nodes = {}
        self.clients = {}
        for i in range(3):
            self.path(i).mkdir(mode=0o700)
            subprocess.run(
                [server, "init-cluster", self.config, str(i + 1)],
                cwd=self.path(i),
                check=True,
            )
            self.clients[i] = client(
                self.home,
                self.ports[i],
                self.secret,
                host=network.hosts[i] if network else "localhost",
            )

    def path(self, i):
        return self.home / f"node-{i + 1}"

    def start(self, i, *, prefix=()):
        assert i not in self.nodes
        self.clients[i].connection_pool.disconnect()
        args = [
            server,
            "serve",
            *self.server_args,
            "--cluster",
            self.config,
            "--node",
            str(i + 1),
            "--password-file",
            self.home / "password",
            "--peer-key-file",
            self.peer,
            "--tls-cert",
            self.home / "localhost.crt",
            "--tls-key",
            self.home / "localhost.key",
            "--peer-ca",
            self.home / "localhost.crt",
        ]
        if self.network:
            args = self.network.command(i, args)
        self.nodes[i] = subprocess.Popen([*prefix, *args], cwd=self.path(i))

    def kill(self, i):
        proc = self.nodes.pop(i)
        proc.kill()
        proc.wait(6)
        self.clients[i].connection_pool.disconnect()

    def info(self, i):
        return self.clients[i].info("replication")

    def leader(self, timeout=14, ignore=()):
        deadline = time.monotonic() + timeout
        reports = {}
        while time.monotonic() < deadline:
            for i, proc in self.nodes.items():
                if proc.poll() is not None:
                    raise AssertionError((i, proc.returncode))
            reports = {}
            for i in set(self.nodes) - set(ignore):
                with contextlib.suppress(redis.ConnectionError, redis.TimeoutError):
                    reports[i] = self.info(i)
            active = [i for i, r in reports.items() if r.get("role") == "master"]
            if (
                len(active) == 1
                and len(reports) >= 2
                and all(r["leader_id"] == active[0] + 1 for r in reports.values())
            ):
                return active[0]
            time.sleep(0.08)
        raise AssertionError(("election timed out", reports))

    def routed(self, *cmd):
        return subprocess.check_output(
            [
                cli,
                "--cluster",
                self.config,
                "--tls-ca",
                self.home / "localhost.crt",
                "--password-file",
                self.home / "password",
                *cmd,
            ],
            cwd=self.home,
            timeout=15,
        ).strip()

    def close(self):
        for i in list(self.nodes):
            self.kill(i)
        for c in self.clients.values():
            c.close()


def refused(fn):
    try:
        fn()
    except redis.ResponseError as err:
        assert (
            "CLUSTERDOWN" in str(err).upper()
            or "MOVED" in str(err).upper()
            or "MAJORITY" in str(err).upper()
            or "ELECTION" in str(err).upper()
        ), err
        return
    raise AssertionError("minority operation unexpectedly succeeded")


def verify(g):
    for i in range(3):
        g.start(i)
    lead = g.leader()
    print("Elected", lead + 1, g.info(lead), flush=True)
    assert g.routed("SET", "greeting", "committed") == b"OK"
    assert g.clients[lead].incr("n") == 1
    assert g.clients[lead].mset({b"\0key": b"\xff", "kept": "one"})
    assert g.clients[lead].set("short", "expired", px=500)
    g.kill(lead)
    active = g.leader()
    assert active != lead
    assert g.clients[active].get(b"\0key") == b"\xff"
    assert g.clients[active].get("short") is None
    assert g.routed("GET", "greeting") == b"committed"
    assert g.clients[active].incr("n") == 2
    print(
        "Killed leader, automatic client routing and committed state passed", flush=True
    )
    g.start(lead)
    active = g.leader()
    time.sleep(0.8)
    assert g.info(lead)["commit_index"] == g.info(active)["commit_index"]
    # The old leader can wake up believing its previous term is still valid.
    # Verify that it cannot answer from its stale view or commit another write.
    g.nodes[active].send_signal(signal.SIGSTOP)
    try:
        elected = g.leader(timeout=20, ignore=(active,))
        assert elected != active
        assert g.clients[elected].set("after", "promoted")
        assert g.clients[elected].incr("n") == 3
    finally:
        g.nodes[active].send_signal(signal.SIGCONT)
    g.clients[active].connection_pool.disconnect()
    refused(lambda: g.clients[active].set("after", "stale"))
    assert g.routed("GET", "after") == b"promoted"
    print("Stopped leader fenced after resumption", flush=True)
    active = g.leader()
    others = list(set(g.nodes) - {active})
    for i in others:
        g.kill(i)
    refused(lambda: g.clients[active].set("minority", "lost"))
    refused(lambda: g.clients[active].get("n"))
    for i in others:
        g.start(i)
    active = g.leader()
    assert g.clients[active].get("n") == b"3"
    assert g.clients[active].get("minority") is None
    print("Quorum loss refused writes and reads, majority recovered", flush=True)
    for i in list(g.nodes):
        g.kill(i)
    for i in range(3):
        g.start(i)
    active = g.leader()
    assert g.routed("GET", "after") == b"promoted"
    assert g.clients[active].get("n") == b"3"
    print("Three-process cold restart retained committed records", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as home:
        group = Group(home)
        try:
            verify(group)
        finally:
            group.close()
