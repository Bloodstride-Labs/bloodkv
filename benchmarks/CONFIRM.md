# One outstanding GET over verified TCP and TLS

The single-request job compares the checked-out revision against BloodKV 0.10.2 at a28d6fb, Redis 8.12.2 and Valkey 9.2.2. In [the workflow](../.github/workflows/read-cost.yml) select `single` and download the cluster-read-samples artifact. The historical 0.10.1 numbers are [separate](SERIAL.md). Use the same host and run when comparing candidates.

## Procedure

On a disposable Ubuntu 24.04 amd64 system with four accessible vCPUs, a full Git checkout, [build dependencies](../README.md), python3-redis, iproute2 and util-linux, run the following. The script uses sudo for private network namespaces.

~~~sh
bash benchmarks/ubuntu.sh /tmp/confirmation-samples single
python3 benchmarks/serial_summary.py /tmp/confirmation-samples/single-*.json
~~~

For both the direct TLS driver and redis-py, one client reads rotating 1 KiB values from sixteen keys. Setup and measurement are sequential. Each engine gets 80 balanced blocks of 512 verified reads, for 40,960 requests per table row. Every process has its own network namespace, with one physical host per run. The client and each of the three servers use separate CPUs. Each reference primary has two replicas and serves GET locally. BloodKV contacts a second voter on every serial GET. The references do not implement the same read barrier.

The [driver](network_reads.py) checks one RPC confirmation per GET for both BloodKV builds. It rejects a term change, grouped or local reads and a missing compact path on 0.11.0. Every row records independent nanosecond timings. CPU time is the sum of all three server process CPU clocks, including all threads. The process_ns entries are in primary-first order. Divide the sum by total GETs to measure cost, or by elapsed block time to measure average server cores. All client work is excluded from server CPU. The [counter definitions](../CLUSTER.md#compact-tcp-confirmations-in-0110) explain which bytes are counted.

## Development runs

[The initial compact version](https://github.com/Bloodstride-Labs/bloodkv/actions/runs/52833307266) used a 31-byte RESP request for all 40,960 direct reads. A [blocking follower trial](https://github.com/Bloodstride-Labs/bloodkv/actions/runs/52833631128) reduced CPU cost while increasing tail latency. A [longer sleep and event queue trial](https://github.com/Bloodstride-Labs/bloodkv/actions/runs/52834024524) had the same trade-off. The default keeps the earlier timing for short gaps and uses the event queue for larger descriptor sets. Trial builds share a version label. Use the SHA-256 in each file to distinguish them. These trials did not beat both references for CPU and p95 and p99.
