# Local cache comparison

[Raw measurements](release-021.json) · [Reproduction script](compare.py)

These measurements cover the shared RESP2 subset on one x86-64 Windows machine running Ubuntu 24.04 user space under WSL2. Each server ran by itself inside an isolated loopback network namespace. BloodKV 0.2.1, Ubuntu Redis 7.0.15 and [Valkey 9.2.2 for Ubuntu Noble](https://valkey.io/download/) used the same redis-benchmark 7.0.15 client.

## Requests per second

Values are medians of six runs. Larger values represent higher throughput.

| Pipeline depth | Server | SET | GET | INCR |
| ---: | --- | ---: | ---: | ---: |
| 1 | BloodKV | 82,137 | 79,372 | 81,439 |
| 1 | Redis | 77,112 | 74,198 | 72,844 |
| 1 | Valkey | 74,385 | 80,128 | 78,041 |
| 16 | BloodKV | 796,727 | 1,039,649 | 976,939 |
| 16 | Redis | 584,068 | 681,361 | 923,624 |
| 16 | Valkey | 518,964 | 642,051 | 667,852 |

BloodKV recorded the highest median throughput for five of six cases. For GET at depth 1, Valkey recorded 80,128 requests per second compared with 79,372 for BloodKV. This difference was less than one percent. Workload and host variance matter.

## Latency

The values below are the medians of the six p95 latency figures printed by redis-benchmark, in milliseconds. Lower values are faster. In pipelined mode the client measures batch timing. Do not treat these figures as per-command round trips.

| Pipeline depth | Server | SET | GET | INCR |
| ---: | --- | ---: | ---: | ---: |
| 1 | BloodKV | 0.311 | 0.347 | 0.331 |
| 1 | Redis | 0.379 | 0.399 | 0.403 |
| 1 | Valkey | 0.391 | 0.343 | 0.351 |
| 16 | BloodKV | 0.791 | 0.551 | 0.599 |
| 16 | Redis | 0.879 | 0.763 | 0.523 |
| 16 | Valkey | 0.923 | 0.763 | 0.735 |

## Workload and interpretation

- Each round uses a new temporary directory and a new server process. The six rounds rotate through every server order. Server affinity was CPU 0 and client affinity was CPU 3.
- A total of 20 concurrent connections use pipeline depths 1 and 16. Each workload warms up with 9,600 requests, then measures 100,160 requests. SET and GET use 10,000 prefilled keys, 64-byte values and the benchmark client's randomized key substitution. INCR targets one counter.
- Each run checks database size, reads back every prefilled key and verifies the exact increment count. No authentication, TLS, scheduled snapshots, append-only logging, replication or persistence was active. Reference server defaults otherwise apply. The benchmark client issues a CONFIG probe. BloodKV does not implement CONFIG and the probe is outside the timed commands.
- The BloodKV process has a smaller feature set, fixed capacities, and a single loopback listener. These numbers cannot predict replication, durable write performance, remote latency or behavior under eviction.
- Host scheduling varied substantially. The fastest median does not mean every round was won. For example, BloodKV's pipelined SET rate ranged from 470,235 to 1,125,393 requests per second. Repeat on dedicated hardware before capacity planning.

## Repeat locally

Use a trusted, disposable Linux machine. Install Redis server and tools, python3-redis and util-linux. Use a Valkey server matching the version under comparison. The release archive used here was valkey-9.2.2-noble-x86_64.tar.gz with published SHA-256 b9269f448de34920e3c3feba967d85cafc242af2d40ebb6f91c5cb697969f48a.

~~~sh
sh scripts/build.sh
/usr/bin/python3 benchmarks/compare.py --binary out/bloodkv \
  --valkey /path/to/valkey-server --rounds 6 --count 100160 --out local.json
~~~

The script chooses free local ports, avoids changing existing servers, checks the clients' responses and refuses to overwrite a previous report. The JSON includes server versions, CPU assignments, a kernel identifier and the BloodKV executable digest.


## Earlier measurements

The [0.2.0 report](linux-amd64.json) and [earlier 0.2.1 development run](linux-021.json) remain available. The latter predates removal of repeated value copies and per-poll map rebuilding. Do not combine those samples with the current results.
