# Cluster reads on a second Linux host

The [Ubuntu 24.04 run](https://github.com/Bloodstride-Labs/bloodkv/actions/runs/52788806391) built revision e5b1702 and the earlier 0.7.0 source. This was a separate machine from the [WSL2 comparison](LOCAL.md). Each cluster still had all three processes on a single host. This evidence does not establish performance across separate physical servers.

BloodKV 0.8.0 default had lower pooled CPU per GET, p95 and p99 than Redis and Valkey on this runner in both layouts. The default used a fresh kernel observation for every timed GET on this host. TCP-only BloodKV consumed more CPU per GET and had higher latency than the local default. Both reference engines serve local primary reads and have different failure semantics.

## Interleaved

One active client at a time, 100 rounds of 1,024 reads per configuration. All clusters stayed up.

| Engine | Median µs | p95 µs | p99 µs | GET/s | Cores | CPU µs/GET | Default p95 wins | Default p99 wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| BloodKV 0.8.0 default | 42.54 | 52.16 | 60.67 | 22,989 | 0.36 | 16.02 | — | — |
| Redis 8.12.2 | 43.88 | 53.62 | 63.46 | 22,244 | 0.37 | 17.19 | 92/100 | 87/100 |
| Valkey 9.2.2 | 44.15 | 54.11 | 63.55 | 22,128 | 0.38 | 17.48 | 93/100 | 89/100 |
| BloodKV 0.7.0 default | 72.35 | 80.71 | 88.61 | 13,583 | 1.17 | 86.13 | 100/100 | 100/100 |
| BloodKV 0.8.0 TCP | 72.16 | 80.21 | 88.60 | 13,612 | 1.17 | 85.84 | 100/100 | 100/100 |

[Individual calls, counters and binary checksums](hosted-interleaved.json)

## Fresh clusters

Ten rounds of 4,096 reads per configuration. Each block started fresh with no other test cluster active.

| Engine | Median µs | p95 µs | p99 µs | GET/s | Cores | CPU µs/GET | Default p95 wins | Default p99 wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| BloodKV 0.8.0 default | 43.88 | 51.39 | 60.35 | 22,296 | 0.36 | 16.36 | — | — |
| Redis 8.12.2 | 45.81 | 55.37 | 64.97 | 21,441 | 0.37 | 17.58 | 9/10 | 9/10 |
| Valkey 9.2.2 | 45.60 | 53.88 | 63.13 | 21,350 | 0.36 | 17.09 | 9/10 | 9/10 |
| BloodKV 0.7.0 default | 71.92 | 78.57 | 85.79 | 13,744 | 1.19 | 86.67 | 10/10 | 10/10 |
| BloodKV 0.8.0 TCP | 72.10 | 79.20 | 86.10 | 13,661 | 1.18 | 86.18 | 10/10 | 10/10 |

[Individual calls, counters and binary checksums](hosted-fresh.json)

## Reproducibility and limits

- All runs used the same single-connection client protocol with TLS, no client pipeline and full verification of each 1 KiB value. Each server had an assigned vCPU. The client had its own vCPU. The previous executable and both reference executables matched the WSL2 run by SHA-256.
- The last two columns count paired rounds in which the new default had the lower percentile. Latencies pool all samples. Throughput is the median block rate. Server CPU sums the three server processes, excluding the client. Average cores are CPU time divided by wall time. CPU µs/GET divides by completed reads. CPU estimates use Linux tick counters. Differences near the tick resolution should be treated cautiously.
- The runner used kernel 7.0.0-1020-azure and redis-py 4.3.4. [The workflow](../.github/workflows/read-cost.yml) runs [the pinned comparison script](ubuntu.sh). The test fails on incorrect values, missing transport checks or unmet durability conditions. It imposes no threshold on timing.
- Host variation matters. On WSL2, the fresh-cluster run had worse p95 and p99 than both references and used more CPU per GET than Redis. Neither layout models a network between physical machines. [The read protocol](../CLUSTER.md#read-confirmation-in-080) describes eligibility for same-host operation.

Recompute the tables from the repository root.

~~~sh
python3 benchmarks/read_summary.py benchmarks/hosted-interleaved.json benchmarks/hosted-fresh.json
~~~
