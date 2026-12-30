# Serial TCP GET

This comparison is limited to a single application client with one outstanding GET at a time. No pipeline is created for initialization or measurement. The raw TLS client sends one RESP2 command, receives the complete reply and verifies it before sending another. The redis-py client uses a blocking GET and verifies the decoded value. Both use the same sixteen 1 KiB records and a verified TLS connection.

BloodKV and its previous release start with `--peer-tcp` and no polling option. Every measured GET must increase the RPC confirmation count by one, with no local observations and no increase in pipeline counters. The driver checks the leader and term around each block. Failure aborts the run. Redis and Valkey use a primary with two replicas. Their GET commands are local primary reads. The server protocols therefore have different consistency costs.

The setup uses a private bridge, separate network namespaces and a separate data directory per server. Each engine gets three server processes, on CPUs 1 through 3. The client runs on CPU 0. Other clusters remain running but receive no client requests while a block is timed. The four engines rotate through a balanced schedule. There is no shared socket, local lock fast path or artificial delay in the timing runs. All voters in a given run still share one physical host.

Each engine and client combination runs 80 blocks of 512 timed GETs. Latencies cover a whole request and reply. CPU per GET sums process CPU clocks for all three servers, including all their threads, divided by completed reads. Average server cores divide the same CPU time by elapsed wall time. CPU excludes the client and work outside the server processes. A drop in cores alone may reflect lower throughput.

## Measured results

In [the final hosted run](https://github.com/Bloodstride-Labs/bloodkv/actions/runs/52817459569), 0.10.1 used 9% less CPU time per direct TLS GET than 0.9.0. P95 and p99 each fell about 20% in this run. Aggregate server cores increased while throughput increased. With redis-py on the same runner, CPU per GET fell 11% but p95 and p99 rose 4% and 6%. Redis and Valkey used less CPU per GET and had lower p95 and p99 in all four final comparisons. The results do not show a general performance win.

On WSL2 the CPU time per GET increased against 0.9.0 with both clients. Direct TLS p95 decreased, p99 increased and both redis-py tail percentiles decreased. Evaluate the matched control in each run. Host load and absolute times differed substantially across runs. The servers shared one machine per run. No timer, cached leader status or kernel lock substitutes for a TCP confirmation here.

Each table pools 40,960 observed latencies per engine. All 40,960 BloodKV GETs in each row used fresh network confirmations, zero grouped reads and zero local confirmations. Cores and CPU per GET are distinct. The former measures utilization, while the latter measures processing cost. Throughput divides total requests by total elapsed block time. [Earlier tuning trials](SERIAL_TRIALS.md) are listed separately.

### Ubuntu runner · direct TLS

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.1 | 44.38 | 54.97 | 74.80 | 68.18 | 1.417 | 20,788 |
| Redis 8.12.2 | 36.69 | 45.20 | 55.53 | 19.41 | 0.502 | 25,839 |
| Valkey 9.2.2 | 37.15 | 44.46 | 55.05 | 19.74 | 0.508 | 25,735 |
| BloodKV 0.9.0 | 56.59 | 69.27 | 93.73 | 75.24 | 1.223 | 16,249 |

[Raw samples and checksums](serial-ubuntu-wire.json) · 7.0.0-1020-azure · redis-py 4.3.4

### Ubuntu runner · redis-py

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.1 | 71.16 | 84.89 | 103.25 | 80.67 | 1.070 | 13,268 |
| Redis 8.12.2 | 56.65 | 68.51 | 78.11 | 21.74 | 0.369 | 16,951 |
| Valkey 9.2.2 | 56.76 | 67.81 | 77.04 | 21.75 | 0.369 | 16,968 |
| BloodKV 0.9.0 | 68.52 | 81.67 | 97.47 | 90.84 | 1.260 | 13,870 |

[Raw samples and checksums](serial-ubuntu-client.json) · 7.0.0-1020-azure · redis-py 4.3.4

### WSL2 · direct TLS

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.1 | 169.16 | 601.12 | 1,089.40 | 286.20 | 1.207 | 4,217 |
| Redis 8.12.2 | 196.77 | 526.12 | 760.61 | 116.37 | 0.478 | 4,106 |
| Valkey 9.2.2 | 193.78 | 504.49 | 724.87 | 115.97 | 0.485 | 4,181 |
| BloodKV 0.9.0 | 157.26 | 616.91 | 1,040.71 | 272.01 | 1.183 | 4,349 |

[Raw samples and checksums](serial-wsl-wire.json) · 6.18.33.2-microsoft-standard-WSL2 · redis-py 4.3.4

### WSL2 · redis-py

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.1 | 394.13 | 1,307.71 | 1,743.91 | 481.22 | 0.879 | 1,826 |
| Redis 8.12.2 | 419.60 | 920.33 | 1,264.99 | 169.63 | 0.353 | 2,079 |
| Valkey 9.2.2 | 438.78 | 943.62 | 1,268.96 | 175.93 | 0.355 | 2,015 |
| BloodKV 0.9.0 | 584.96 | 1,419.37 | 1,849.62 | 455.15 | 0.677 | 1,487 |

[Raw samples and checksums](serial-wsl-client.json) · 6.18.33.2-microsoft-standard-WSL2 · redis-py 4.3.4

## Reproduce

Use a disposable Ubuntu 24.04 amd64 VM with at least four available vCPUs, a full Git clone, the [build dependencies](../README.md), python3-redis, iproute2 and util-linux. The trusted benchmark script uses sudo to build a private network namespace and run the isolated test programs. To repeat this historical comparison, first check out commit 71319a2. Its script builds that revision and 0.9.0 at 9759f52, then verifies the pinned Redis and Valkey downloads by checksum.

~~~sh
bash benchmarks/ubuntu.sh /tmp/serial-read-results single
python3 benchmarks/serial_summary.py /tmp/serial-read-results/single-*.json
~~~

[Network driver](network_reads.py) · [Hosted job](../.github/workflows/read-cost.yml) · [Quorum and storage limits](../CLUSTER.md#storage-stalls-in-0100)
