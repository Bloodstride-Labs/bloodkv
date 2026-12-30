# Local cache comparison

[Raw measurements](linux-amd64.json) · [Reproduction script](compare.py)

These measurements cover the shared RESP2 subset on one x86-64 Windows machine running Ubuntu 24.04 user space under WSL2. Each server ran by itself inside an isolated loopback network namespace. BloodKV 0.2.0, Ubuntu Redis 7.0.15 and [Valkey 9.2.2 for Ubuntu Noble](https://valkey.io/download/) used the same redis-benchmark 7.0.15 client.

## Requests per second

Values are medians of six runs. Larger values represent higher throughput.

| Pipeline depth | Server | SET | GET | INCR |
| ---: | --- | ---: | ---: | ---: |
| 1 | BloodKV | 74,290 | 68,938 | 71,170 |
| 1 | Redis | 67,741 | 60,118 | 62,022 |
| 1 | Valkey | 58,262 | 55,355 | 64,894 |
| 16 | BloodKV | 607,387 | 602,219 | 814,309 |
| 16 | Redis | 411,475 | 479,489 | 678,228 |
| 16 | Valkey | 439,374 | 442,626 | 597,369 |

## Latency

The values below are the medians of the six p95 latency figures printed by redis-benchmark, in milliseconds. Lower values are faster. In pipelined mode the client measures batch timing. Do not treat these figures as per-command round trips.

| Pipeline depth | Server | SET | GET | INCR |
| ---: | --- | ---: | ---: | ---: |
| 1 | BloodKV | 0.403 | 0.439 | 0.455 |
| 1 | Redis | 0.483 | 0.575 | 0.515 |
| 1 | Valkey | 0.559 | 0.563 | 0.467 |
| 16 | BloodKV | 1.039 | 1.043 | 0.683 |
| 16 | Redis | 1.215 | 1.063 | 0.723 |
| 16 | Valkey | 1.175 | 1.255 | 0.819 |

## Workload and interpretation

- Each round uses a new temporary directory and a new server process. The six rounds rotate through every server order. Server affinity was CPU 0 and client affinity was CPU 3.
- A total of 20 concurrent connections use pipeline depths 1 and 16. Each workload warms up with 9,600 requests, then measures 100,160 requests. SET and GET use 10,000 prefilled keys, 64-byte values and the benchmark client's randomized key substitution. INCR targets one counter.
- Each run checks database size, reads back every prefilled key and verifies the exact increment count. No authentication, TLS, scheduled snapshots, append-only logging, replication or persistence was active. Reference server defaults otherwise apply. The benchmark client issues a CONFIG probe. BloodKV does not implement CONFIG and the probe is outside the timed commands.
- The BloodKV process has a smaller feature set, fixed capacities, and a single loopback listener. These numbers cannot predict replication, durable write performance, remote latency or behavior under eviction.
- Host scheduling varied substantially. The fastest median does not mean every round was won. For example, BloodKV's pipelined SET rate ranged from 206,942 to 690,759 requests per second. Repeat on dedicated hardware before capacity planning.

## Repeat locally

Use a trusted, disposable Linux machine. Install Redis server and tools, python3-redis and util-linux. Use a Valkey server matching the version under comparison. The release archive used here was valkey-9.2.2-noble-x86_64.tar.gz with published SHA-256 b9269f448de34920e3c3feba967d85cafc242af2d40ebb6f91c5cb697969f48a.

~~~sh
sh scripts/build.sh
/usr/bin/python3 benchmarks/compare.py --binary out/bloodkv \
  --valkey /path/to/valkey-server --rounds 6 --count 100160 --out local.json
~~~

The script chooses free local ports, avoids changing existing servers, checks the clients' responses and refuses to overwrite a previous report. The JSON includes server versions, CPU assignments, a kernel identifier and the BloodKV executable digest.
