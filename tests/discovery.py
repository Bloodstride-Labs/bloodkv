"""Probe before the election and issue an increment only after discovery."""
import subprocess
import tempfile
import time
from pathlib import Path

from cluster import Group, cli


def exercise(g):
    command = [
        cli, "--cluster", g.config, "--tls-ca", g.home / "localhost.crt",
        "--password-file", g.home / "password", "INCR", "once",
    ]
    request = subprocess.Popen(command, stdout=subprocess.PIPE, cwd=g.home)
    try:
        time.sleep(4.25)
        assert request.poll() is None, "discovery ended before a full election interval"
        for i in range(3):
            g.start(i)
        stdout, _ = request.communicate(timeout=14)
        assert request.returncode == 0 and stdout.strip() == b"1"
    finally:
        if request.poll() is None:
            request.kill()
            request.wait(3)
    for expected in range(2, 5):
        lead = g.leader(20)
        g.kill(lead)
        # Deliberately do not wait for the replacement before using the CLI.
        assert int(g.routed("INCR", "once")) == expected
        assert int(g.routed("GET", "once")) == expected
        g.start(lead)
        g.leader(25)
        time.sleep(.65)
    print("Late startup and three immediate failover commands applied exactly once in this run")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        g = Group(Path(folder))
        try:
            exercise(g)
        finally:
            g.close()
