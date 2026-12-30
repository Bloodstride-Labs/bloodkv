"""Isolated Ethernet switch and power controller for three disposable guests."""

import contextlib
import itertools
import os
import queue
import secrets
import socket
import subprocess as sp
import sys
import threading
import time
from pathlib import Path

kernel = Path(sys.argv[1])
step = int(os.environ.get("BKV_TEST_CLOCK_STEP", "0"))
if not 0 <= step <= 3600:
    raise ValueError("clock step must be between 0 and 3600 seconds")
assert kernel.is_file() and Path("initrd.gz").is_file()
procs = {}
ports = {}
outputs = {}


def switch(n, s):
    # QEMU socket netdev prefixes each Ethernet frame with a big-endian u32.
    f = s.makefile("rb")
    try:
        while True:
            header = f.read(4)
            if not header:
                break
            length = int.from_bytes(header, "big")
            assert 0 < length <= 65536
            buf = f.read(length)
            if len(buf) != length:
                break
            for m, (stream, lock) in list(ports.items()):
                if n != m:
                    with lock, contextlib.suppress(OSError):
                        stream.sendall(header + buf)
    except OSError:
        pass
    finally:
        f.close()
        s.close()


def watch(n, proc, q):
    for raw in proc.stdout:
        msg = raw.decode(errors="replace").strip()
        if msg:
            print(n, msg[:145], flush=True)
        q.put(msg)
    q.put(None)


def start(i):
    a, b = socket.socketpair()
    flags = [
        "qemu-system-x86_64",
        "-nodefaults",
        "-no-reboot",
        "-nographic",
        "-display",
        "none",
        "-monitor",
        "none",
        "-serial",
        "stdio",
        "-cpu",
        "max",
        "-smp",
        "1",
        "-m",
        "288",
        "-accel",
        "tcg",
        "-kernel",
        str(kernel),
        "-initrd",
        "initrd.gz",
        "-append",
        f"console=ttyS0 quiet loglevel=3 rdinit=/init panic=-1 member={i} net.ifnames=0",
        "-netdev",
        f"socket,fd={b.fileno()},id=lab",
        "-device",
        f"virtio-net-pci,netdev=lab,mac=52:54:00:12:00:0{i}",
        "-drive",
        f"file=disk{i},if=virtio,format=raw,cache=none",
    ]
    if step:
        # Change only the disposable guest RTC. Keep test certificates valid.
        when = time.gmtime(time.time() + step * (i - 1))
        flags.extend(["-rtc", "base=" + time.strftime("%Y-%m-%dT%H:%M:%S", when)])
    proc = sp.Popen(
        flags, pass_fds=[b.fileno()], stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.STDOUT
    )
    b.close()
    procs[i] = proc
    ports[i] = a, threading.Lock()
    q = outputs[i] = queue.Queue()
    threading.Thread(target=switch, args=(i, a), daemon=True).start()
    threading.Thread(target=watch, args=(i, proc, q), daemon=True).start()


def kill(i):
    print("Cutting guest power", i, flush=True)
    p = procs.pop(i)
    ports.pop(i)
    p.kill()
    p.wait(6)


def wait(i, tag, timeout=75):
    deadline = time.monotonic() + timeout
    while True:
        v = outputs[i].get(timeout=max(0, deadline - time.monotonic()))
        if v is None:
            raise RuntimeError((i, "early exit"))
        if v.startswith(tag):
            return v[len(tag) :]


def cli(i, command):
    procs[i].stdin.write((command + "\n").encode())
    procs[i].stdin.flush()
    return wait(i, "RESULT=", 50)


def startup():
    for i in (1, 2, 3):
        start(i)
    stamps = [int(wait(i, "GUEST_READY ")) for i in procs]
    if step >= 60:
        for a, b in itertools.pairwise(stamps):
            assert abs((b - a) - step) < 30, stamps
    print("Guest wall clocks", stamps, flush=True)
    time.sleep(7)


try:
    startup()
    leader = int(cli(1, "LEADER"))
    first = secrets.token_hex(9)
    assert cli(leader, "SET " + first) in ("OK", "+OK")
    kill(leader)
    survivor = next(iter(procs))
    time.sleep(6)
    assert cli(survivor, "GET") == first
    assert cli(survivor, "BILL") == first
    second = secrets.token_hex(9)
    assert cli(survivor, "SET " + second) in ("OK", "+OK")
    for i in list(procs):
        kill(i)
    startup()
    for i in (1, 2, 3):
        assert cli(i, "GET") == second
        assert cli(i, "BILL") == second
    print(
        "Acknowledged pairs survived leader power cut, degraded write and full guest restart",
        flush=True,
    )
finally:
    for i in list(procs):
        kill(i)
