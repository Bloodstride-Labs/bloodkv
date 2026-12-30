# Single-client GET with a fresh majority

These are historical measurements for 0.6.0. To reproduce them use the 0.6.0 source at commit db9ef12. See [the current default](ADAPTIVE.md) for 0.7.0.

This test isolates the client read from the write benchmarks in [DURABLE.md](DURABLE.md). The client uses one existing TLS connection and one outstanding operation at a time. A GET on the leader still requires a new voter response. The Redis and Valkey primary reads are local. The three engines use different consistency protocols.

## Results on four assigned vCPUs

Each row contains 24,576 measured reads across six fresh clusters. Latencies in microseconds are pooled across requests. Throughput is the median of six round rates. CPU is the sum of user and kernel CPU time across all three server processes divided by elapsed time, excluding the client. The /proc counters have tick granularity.

| Configuration | Server | Median µs | p95 µs | p99 µs | GET/s | CPU cores |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [Polling enabled](read-tuned.json) | BloodKV 0.6.0 | 121.34 | 324.28 | 750.85 | 6,207 | 1.94 |
| Same run | Redis 8.12.2 | 142.00 | 429.03 | 1,058.78 | 5,049 | 0.33 |
| Same run | Valkey 9.2.2 | 187.89 | 641.11 | 1,109.10 | 3,880 | 0.35 |
| [Default polling off](read-default.json) | BloodKV 0.6.0 | 272.31 | 709.01 | 1,038.63 | 3,014 | 0.51 |
| Same run | Redis 8.12.2 | 172.84 | 552.15 | 921.71 | 3,946 | 0.35 |
| Same run | Valkey 9.2.2 | 145.47 | 454.64 | 774.54 | 5,328 | 0.34 |

With the 400 µs option BloodKV had the lowest median in all six paired rounds. It used about two cores while serving a single busy reader. The default build waits for socket readiness and was slower than both references. The two runs were separate. Host scheduling varied considerably even for the unchanged reference binaries. The p95 ordering also varied by round.

## Conditions

- One Ubuntu 24.04 WSL2 host with local Linux storage and a private loopback network. Each engine ran alone with three server processes. The client, primary and two peers used vCPUs 0, 1, 2 and 3 respectively. The affinity was identical across engines. The polling option applied to BloodKV only.
- Same verified TLS and single-shard setup as [the replicated write tests](DURABLE.md). Before reads, the driver wrote 16 distinct 1 KiB binary values, checked durable acknowledgements and waited for convergence. Each run used a new cluster. Each of the six server orders ran once.
- A single redis-py client called GET against the primary, cycling over the 16 keys. The driver verified the entire value on every read, including 16 warmups. The timed interval covers command submission and response decoding. The throughput calculation includes value verification and client loop overhead. Failover and cluster setup are outside timing.
- This focused test uses more samples and explicit CPU placement. Do not infer a release-to-release speedup from the older mixed workload. Measure your own network, contention, hit rate and CPU budget before enabling polling. Shared and multi-host systems may have very different results.

## Reproduce

Build the checkout with `sh scripts/build.sh`. Use a disposable Linux VM with at least four available CPUs, python3-redis, openssl, util-linux, iproute2 and TLS-enabled reference binaries. Adjust the two absolute binary paths. Run each command in a new private network namespace with loopback enabled.

~~~sh
sudo unshare -n bash
ip link set lo up
opts=(--engine out/bloodkv --redis /opt/redis/usr/bin/redis-server --valkey /usr/local/bin/valkey-server --pin --rounds 6 --count 4096)
python3 benchmarks/reads.py "${opts[@]}" --spin-us 400 --out tuned.json
python3 benchmarks/reads.py "${opts[@]}" --out default.json
python3 benchmarks/read_summary.py tuned.json default.json
exit
~~~

[Driver](reads.py) · [Aggregation](read_summary.py) · [Failure tests](../tests/read_index.py) · [Guest power test](../tests/power/README.md)
