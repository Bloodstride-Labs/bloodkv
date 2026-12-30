# Replicated durability benchmark

[Current single-client reads and CPU measurements](ADAPTIVE.md)

This comparison covers one logical shard, three local server processes and verified TLS per engine. BloodKV commits through a voting majority. Redis and Valkey run in cluster mode with one slot owner and two replicas, all with append-only persistence and appendfsync always. The tests exercise steady-state replication. Their election and read semantics differ. This is not a comparison of horizontal sharding, geographical replication or failover safety.

**Read each cell as median milliseconds / p95 milliseconds / operations per second.** Lower latencies and higher rates are better. The latency columns pool all 768 measured client operations per cell. Throughput is the median of the six round rates, including scheduling. A rate is not the reciprocal of the median.

## One client

| Operation | BloodKV 0.5.0 | Redis 8.12.2 | Valkey 9.2.2 |
| --- | ---: | ---: | ---: |
| SET | 3.757 / 18.776 / 200 | 6.179 / 22.213 / 117 | 7.198 / 22.125 / 103 |
| INCR | 3.757 / 17.860 / 177 | 5.481 / 19.316 / 143 | 5.731 / 20.658 / 114 |
| MSET | 4.193 / 18.350 / 177 | 5.940 / 20.800 / 131 | 5.608 / 22.241 / 133 |
| GET | 0.453 / 1.160 / 1,844 | 0.249 / 0.569 / 3,192 | 0.253 / 0.578 / 2,966 |

## Eight concurrent clients

| Operation | BloodKV 0.5.0 | Redis 8.12.2 | Valkey 9.2.2 |
| --- | ---: | ---: | ---: |
| SET | 10.231 / 25.866 / 679 | 28.087 / 51.518 / 269 | 24.648 / 42.837 / 328 |
| INCR | 7.440 / 20.969 / 891 | 19.345 / 35.543 / 383 | 18.416 / 35.212 / 407 |
| MSET | 8.973 / 23.150 / 762 | 27.586 / 51.217 / 245 | 25.030 / 48.059 / 293 |
| GET | 2.828 / 6.325 / 2,305 | 3.297 / 7.586 / 1,883 | 3.110 / 7.093 / 2,164 |

[One client](sync-1.json) · [Eight clients](sync-8.json) · [Reproduction script](durable.py) · [Earlier 0.4.0 pilot](pre-sync.json)

BloodKV's medians and p95s were lower on all three write workloads at both concurrency levels. Its GETs were faster with eight clients, but slower with a single client. Relative ordering varied by round. The single-client GET confirms leadership with another voter for each read. Redis and Valkey serve a local primary read. The eight-client path can share a fresh confirmation across requests that arrived together. No client-side batching of separate user operations was used.

## What was timed

- Each configuration ran six rounds, one per permutation of server order. A fresh temporary cluster was created for each round. All three processes of an engine ran on a shared Ubuntu 24.04 WSL2 machine with local Linux storage and loopback networking. The test driver used Python and redis-py, authenticated TLS connections and the same keys. Only one cluster ran at a time. The driver connected directly to the current leader or slot owner. Leader discovery, setup and warmup were outside timing.
- Each workload warmed up with eight operations and measured 128. SET writes a 1 KiB value across 16 keys. INCR updates a shared counter. MSET replaces eight 256-byte values in one request. GET reads the 1 KiB records. All keys use one hash tag. The script checks values, final counts, follower convergence and every returned write acknowledgement. It aborts on a failed durability threshold.
- BloodKV replies after syncing the leader's entry and receiving a durable acknowledgement for that entry from at least one more voter. It also confirms a current majority before each group. Reads are quorum-confirmed. The 0.4.0 pilot used one shorter 64-sample round and is only a diagnostic reference.
- For the reference servers the client sends the mutation, WAIT 1 5000 and WAITAOF 1 1 5000 together on the same connection, outside MULTI. It checks all three results. WAIT prompts a replication acknowledgement. The final [Redis WAITAOF](https://redis.io/docs/latest/commands/waitaof/) or [Valkey WAITAOF](https://valkey.io/commands/waitaof/) reply must report one local fsync and at least one replica fsync. In a pilot, using WAITAOF alone took around half a second per write. The faster sequence is used for both published tables. The client pays for decoding the extra replies, and WAITAOF alone does not provide Raft consensus.
- The test is sensitive to disk flush latency, scheduling and TLS overhead. The servers share underlying hardware. A single local benchmark cannot predict performance under a cross-host deployment or a full loss of power. The earlier standalone benchmark measures a different configuration.

## Reproduce

Use a disposable Linux VM with Python 3, python3-redis, openssl, iproute2 and util-linux. Use builds of Redis and Valkey that include TLS and WAITAOF. The raw JSON files contain binary checksums and exact client versions. Install the server binaries in the example paths or adjust them below. Run the test from the BloodKV checkout after building it. The lab must resolve localhost to loopback.

~~~sh
for n in 1 8
do
  sudo unshare -n sh -ec '
    ip link set lo up
    /usr/bin/python3 benchmarks/durable.py --engine out/bloodkv \
      --redis /opt/redis/usr/bin/redis-server --valkey /usr/local/bin/valkey-server \
      --rounds 6 --parallel "$1" --count 128 --out "new-$1.json"
  ' sh "$n"
done
~~~

All generated credentials, test certificates, data and port assignments are temporary. Use only trusted executables in this isolated environment.
