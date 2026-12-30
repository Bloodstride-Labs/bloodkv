"""Run a five-minute TCP cart workload with failover and restart checks."""

import concurrent.futures as cf
import os
import tempfile
import time
from pathlib import Path

import cluster
from cluster import Group

if __name__ == "__main__":
    cluster.server = Path(os.environ["ENGINE"]).resolve(strict=True)
    with tempfile.TemporaryDirectory() as tmp:
        g = Group(tmp, server_args=("--peer-tcp",))
        try:
            for i in range(3):
                g.start(i)
            lead = g.leader(25)
            c = g.clients[lead]
            start = time.monotonic()
            deadline = start + 300

            def writer(i):
                receipt = b"r" * 2048
                index = 0
                while time.monotonic() < deadline:
                    key = f"cart:{i}:{index % 64}"
                    stamp = f"{i}-{index}".encode()
                    assert c.mset(
                        {
                            key: stamp,
                            key + ":receipt": stamp + receipt,
                            key + ":total": index,
                        }
                    )
                    assert c.mget([key, key + ":total"]) == [stamp, str(index).encode()]
                    assert c.get(key) == stamp
                    index += 1
                return index

            peak = [0] * 3
            progress = start + 60

            def check(counts, c):
                for i, count in enumerate(counts):
                    for j in range(max(0, count - 64), count):
                        key = f"cart:{i}:{j % 64}"
                        stamp = f"{i}-{j}".encode()
                        assert c.mget([key, key + ":receipt", key + ":total"]) == [
                            stamp,
                            stamp + b"r" * 2048,
                            str(j).encode(),
                        ]

            with cf.ThreadPoolExecutor(8) as pool:
                jobs = [pool.submit(writer, n) for n in range(8)]
                while any(not j.done() for j in jobs):
                    for i, p in g.nodes.items():
                        rss = int(
                            next(
                                row
                                for row in Path(f"/proc/{p.pid}/status")
                                .read_text()
                                .splitlines()
                                if row.startswith("VmRSS:")
                            ).split()[1]
                        )
                        peak[i] = max(peak[i], rss)
                    if time.monotonic() >= progress:
                        print(
                            "Elapsed",
                            int(time.monotonic() - start),
                            "s",
                            g.info(lead)["commit_index"],
                            "entries, peak RSS",
                            peak,
                            flush=True,
                        )
                        progress += 60
                    time.sleep(0.2)
                counts = [j.result() for j in jobs]
            stop = time.monotonic()
            print(
                "300s mixed workload:",
                counts,
                sum(counts),
                "successful MSETs with paired MGETs, elapsed",
                round(stop - start, 3),
                "peak RSS KiB",
                peak,
                flush=True,
            )
            check(counts, c)
            assert g.info(lead)["local_read_checks"] == 0
            print("Committed prefix at finish", g.info(lead), flush=True)
            g.kill(lead)
            new = g.leader(25)
            check(counts, g.clients[new])
            g.start(lead)
            g.leader(25)
            for i in range(3):
                g.kill(i)
            for i in range(3):
                g.start(i)
            cold = g.leader(25)
            check(counts, g.clients[cold])
            print(
                "Every rolling key, receipt and total matched after failover and cold start",
                flush=True,
            )
        finally:
            g.close()
