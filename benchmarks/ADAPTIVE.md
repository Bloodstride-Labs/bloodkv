# Single-client GET in BloodKV 0.7.0

Historical results from commit 09cabfa. See the [0.8.0 read comparison](LOCAL.md) for the current server path.

A complete GET on the leader still requires a fresh TLS response from a second voter. The new default changes how the event loop waits. Redis and Valkey use local primary reads. All three engines run as single-shard clusters with two additional nodes. See [cluster setup and durable acknowledgements](DURABLE.md).

The new default had lower pooled median latency and higher median throughput than Redis and Valkey in both runs. It used about 19–20% less server CPU per GET than the earlier fixed 400 µs mode. That mode was still faster at the median. Blocking mode and both reference engines used less CPU. BloodKV p95 trailed both reference servers in the interleaved run and led both in the fresh-cluster run. Redis had a lower p99 in both runs.

## Interleaved clusters

Each configuration ran 40 blocks of 768 measured calls for 30,720 samples. All five clusters stayed up. Only one received client requests during a timed block. The remaining servers could perform background work. Short blocks put the comparisons closer together in time on a variable host.

| Engine | Median µs | p95 µs | p99 µs | GET/s | Cores | CPU µs/GET | BloodKV 0.7.0 median wins |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.7.0 default | 124.05 | 380.53 | 692.74 | 5,894 | 1.49 | 266.28 | — |
| Redis 8.12.2 | 140.19 | 340.36 | 568.79 | 5,715 | 0.32 | 57.94 | 33/40 |
| Valkey 9.2.2 | 138.96 | 349.77 | 599.89 | 5,772 | 0.32 | 59.57 | 36/40 |
| BloodKV 0.6.0 default | 244.57 | 555.95 | 892.63 | 3,543 | 0.49 | 147.46 | 40/40 |
| BloodKV 0.6.0 fixed 400 µs | 120.49 | 352.46 | 629.82 | 6,074 | 1.95 | 327.80 | 13/40 |

[Raw interleaved samples](read-adaptive.json)

## Fresh clusters

Each configuration ran ten blocks of 4,096 measured calls for 40,960 samples. Each block started a fresh cluster with no other test cluster running. This reduces background interference but increases the time between configurations.

| Engine | Median µs | p95 µs | p99 µs | GET/s | Cores | CPU µs/GET | BloodKV 0.7.0 median wins |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.7.0 default | 130.08 | 374.99 | 771.64 | 5,879 | 1.50 | 270.51 | — |
| Redis 8.12.2 | 139.87 | 385.25 | 664.52 | 5,491 | 0.33 | 61.28 | 9/10 |
| Valkey 9.2.2 | 147.08 | 459.39 | 882.12 | 5,236 | 0.34 | 70.56 | 9/10 |
| BloodKV 0.6.0 default | 255.73 | 640.02 | 980.48 | 3,353 | 0.50 | 160.40 | 10/10 |
| BloodKV 0.6.0 fixed 400 µs | 123.23 | 384.32 | 922.48 | 6,533 | 1.88 | 337.65 | 3/10 |

[Raw fresh-cluster samples](read-fresh.json)

## Idle and intermittent traffic

After a burst of 50 GETs, the driver measured ten seconds without requests and ten seconds waiting 10 ms between GETs. These short samples include cluster heartbeats. CPU values use the three server processes and exclude the client.

| Setting | Idle cores | Intermittent cores | Reads |
| --- | ---: | ---: | ---: |
| default | 0.0090 | 0.0410 | 868 |
| blocking | 0.0080 | 0.0400 | 869 |
| fixed | 0.0110 | 0.1319 | 863 |

[Low-traffic measurements](read-idle.json) · [Test](read_idle.py)

## How to read the tables

The last column counts rounds where the 0.7.0 default had a lower median than that row. Latency percentiles pool all individual measurements. The rate is the median of the per-block rates, including client checks and loop overhead. CPU time sums user and kernel ticks across all three server processes. Cores divide that time by measured wall time. CPU µs/GET divides it by operation count. Linux tick counters are coarse, especially for short blocks. The client and idle clusters are excluded from that CPU figure.

The single client sent one verified TLS GET at a time to an existing primary connection, cycling over 16 keys with distinct 1 KiB binary values. Every value was checked in full. Setup, leader discovery, 16 warmup reads per block and initial replicated writes are outside timing. Each set of ten rounds visits every position twice and follows each other configuration twice. All tests ran inside a private loopback network on one Ubuntu 24.04 WSL2 host. CPU affinity was the same in each case, with the client on vCPU 0, primary on 1 and peers on 2 and 3. The 0.7.0 server received no polling argument. No performance setting changed between rounds. Every independent BloodKV read required a fresh voter response.

The reference rows are not evidence for a remote network or a different CPU budget. Both comparison files include Linux kernel, redis-py version and executable hashes. Intermediate development trials with shorter windows lost to both references. The published tables cover the same final executable, 332f7c66186805e3931e5bfc1c0ab9613c05ca38b754258d4867e8022181afb2.

## Reproduce

Use a disposable Ubuntu 24.04 VM with at least four available CPUs, python3-redis, iproute2, openssl, util-linux and TLS-enabled server binaries. Build the checkout with `sh scripts/build.sh`. Supply an unmodified 0.6.0 binary as the previous engine and adjust absolute paths.

~~~sh
sudo unshare -n bash
ip link set lo up
servers=(--pin --engine out/bloodkv --previous /opt/lab/original --redis /opt/redis/usr/bin/redis-server --valkey /usr/local/bin/valkey-server)
python3 benchmarks/reads.py "${servers[@]}" --interleave --rounds 40 --count 768 --out short.json
python3 benchmarks/reads.py "${servers[@]}" --rounds 10 --count 4096 --out fresh.json
python3 benchmarks/read_summary.py short.json fresh.json
python3 benchmarks/read_idle.py --engine out/bloodkv --out idle.json
exit
~~~

[Driver](reads.py) · [Summary script](read_summary.py) · [Read and recovery checks](../CLUSTER.md#recovery-and-read-checks)
