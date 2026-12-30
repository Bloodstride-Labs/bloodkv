# Single-client cluster reads in BloodKV 0.8.0

[Results on a separate Ubuntu runner](HOSTED.md) include both layouts and their raw samples.

All clients used TCP, TLS and the same Python driver on one Ubuntu 24.04 WSL2 host. The BloodKV default recognizes a same-user, all-loopback cluster and can confirm a second voter's exact current state through the Linux kernel. Redis and Valkey answer GET locally at the primary. Their failover and read semantics differ. Use the TCP control when judging the cost of per-read peer traffic. No run here measures a physical network.

## Interleaved measurements

All five clusters were available. One client sent requests to one cluster at a time. Each configuration ran in 100 blocks of 1,024 calls. This reduced time between comparisons but left idle clusters doing background work.

| Engine | Median µs | p95 µs | p99 µs | GET/s | Server cores | CPU µs/GET | 0.8.0 wins, p95 / p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.8.0 default | 143.30 | 390.76 | 727.30 | 5,549 | 0.31 | 60.84 | — |
| Redis 8.12.2 | 148.46 | 438.14 | 807.36 | 5,322 | 0.34 | 70.51 | 62 / 51 |
| Valkey 9.2.2 | 146.32 | 422.69 | 765.55 | 5,336 | 0.33 | 67.29 | 57 / 49 |
| BloodKV 0.7.0 default | 131.21 | 438.00 | 1,002.72 | 5,433 | 1.46 | 286.62 | 60 / 63 |
| BloodKV 0.8.0 TCP control | 130.03 | 428.80 | 996.53 | 5,617 | 1.44 | 281.45 | 61 / 70 |

The default used 102,399 local checks in 102,400 timed GETs. The TCP control used zero. [Raw calls and counters](read-local.json)

## Fresh-cluster measurements

Each block ran alone with a new three-process cluster. Every configuration had ten blocks of 4,096 calls. Startup, discovery, TLS setup and initial replication were outside the timer. There is more opportunity for changes in host load between blocks.

| Engine | Median µs | p95 µs | p99 µs | GET/s | Server cores | CPU µs/GET | 0.8.0 wins, p95 / p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.8.0 default | 182.37 | 530.57 | 897.88 | 4,464 | 0.32 | 77.88 | — |
| Redis 8.12.2 | 162.33 | 450.58 | 668.29 | 4,692 | 0.34 | 73.49 | 4 / 2 |
| Valkey 9.2.2 | 161.49 | 491.28 | 781.08 | 5,001 | 0.35 | 81.30 | 4 / 3 |
| BloodKV 0.7.0 default | 132.64 | 370.37 | 695.85 | 5,507 | 1.51 | 272.71 | 1 / 4 |
| BloodKV 0.8.0 TCP control | 146.74 | 447.25 | 776.76 | 4,969 | 1.51 | 310.79 | 4 / 6 |

The default used 40,960 local checks in 40,960 timed GETs. The TCP control used zero. [Raw calls and counters](read-local-fresh.json)

## Interpretation

The last column counts rounds in which the new default had a lower p95 and lower p99 respectively than the specified row. The denominator is 100 in the interleaved test and ten in the fresh test. Individual rounds can disagree with the pooled ordering. These are observations from a shared computer. Small differences, particularly p99, can change on another run. The kernel check is specific to cooperating voters on the same machine. It does not remove the need for independent failure domains.

Latency percentiles pool all measured calls within each configuration. The GET/s column is the median of block rates. CPU is the sum of user and kernel ticks over all three processes of the engine being measured, excluding the client and other engines. Server cores divide CPU time by elapsed time. CPU µs/GET divides CPU time by completed operations. Ticks are coarse over a short block. The tables aggregate CPU across blocks.

Every dataset started with 16 binary values of 1 KiB each, written with the [replicated durability checks](DURABLE.md). The client waited for convergence and checked the complete returned value on each of 16 warmups and every timed read. There was one outstanding command at a time. A block's rate includes response verification and driver loop overhead. The latency samples include the client library and TLS round trip.

Each configuration occupied each position twice per ten rounds. Each other configuration preceded it twice. Client CPU 0, primary CPU 1 and peer CPUs 2 and 3 were assigned equally. The previous build used its own defaults. The TCP control used the current binary with --peer-tcp on every voter. Both default configurations received no polling or transport flags. BloodKV 0.8.0 reported the number of live local checks through INFO replication. The driver checked that the TCP control performed none.

BloodKV used fewer total server cores in both layouts. Interleaved CPU per GET, p95 and p99 were lower than both references. The p99 result against Valkey reversed in 51 of 100 paired blocks. With fresh clusters the default used more CPU per GET than Redis and had higher tail latency than both references. A lower core count alone can reflect reduced throughput.

## Reproduce

Use an isolated Ubuntu 24.04 amd64 VM with at least four available CPUs, a supported local filesystem such as ext4, normal /proc visibility, python3-redis, iproute2, OpenSSL, util-linux and the reference server binaries with TLS. Compile BloodKV with `sh scripts/build.sh`. Provide a 0.7.0 executable built at 09cabfa. Run in a new private network namespace with only loopback enabled. Adjust absolute paths to match your installation.

~~~sh
sudo unshare -n bash
ip link set lo up
engines=(--pin --transport-control --engine out/bloodkv --previous /opt/lab/original --redis /opt/redis/usr/bin/redis-server --valkey /usr/local/bin/valkey-server)
python3 benchmarks/reads.py "${engines[@]}" --interleave --rounds 100 --count 1024 --out interleaved.json
python3 benchmarks/reads.py "${engines[@]}" --rounds 10 --count 4096 --out fresh.json
python3 benchmarks/read_summary.py interleaved.json fresh.json
exit
~~~

Both tables use the same locally compiled 0.8.0 binary, SHA256 `065ad130ba391f9d90303b01314c285a369caef9d8df01dff43eb9992473d0a8`. Each raw file includes the kernel version, client library version, executable checksums, elapsed intervals and individual latencies. Different build directories can change the complete binary checksum.

[A second-host workflow](../.github/workflows/read-cost.yml) builds both revisions and checks the SHA-256 digests of the reference downloads. It saves its measurements separately and has no performance threshold.

[Benchmark driver](reads.py) · [Aggregation](read_summary.py) · [Transport protocol and limits](../CLUSTER.md#read-confirmation-in-080) · [Previous default](ADAPTIVE.md)
