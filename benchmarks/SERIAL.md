# Serial TCP GET

This comparison is limited to a single application client with one outstanding GET at a time. No pipeline is created for initialization or measurement. The raw TLS client sends one RESP2 command, receives the complete reply and verifies it before sending another. The redis-py client uses a blocking GET and verifies the decoded value. Both use the same sixteen 1 KiB records and a verified TLS connection.

BloodKV and its previous release start with `--peer-tcp` and no polling option. Every measured GET must increase the RPC confirmation count by one, with no local observations and no increase in pipeline counters. The driver checks the leader and term around each block. Failure aborts the run. Redis and Valkey use a primary with two replicas. Their GET commands are local primary reads. The server protocols therefore have different consistency costs.

The setup uses a private bridge, separate network namespaces and a separate data directory per server. Each engine gets three server processes, on CPUs 1 through 3. The client runs on CPU 0. Other clusters remain running but receive no client requests while a block is timed. The four engines rotate through a balanced schedule. There is no shared socket, local lock fast path or artificial delay in the timing runs. All voters in a given run still share one physical host.

Each engine and client combination runs 80 blocks of 512 timed GETs. Latencies cover a whole request and reply. CPU per GET sums process CPU clocks for all three servers, including all their threads, divided by completed reads. Average server cores divide the same CPU time by elapsed wall time. CPU excludes the client and work outside the server processes. A drop in cores alone may reflect lower throughput.

## Reproduce

Use a disposable Ubuntu 24.04 amd64 VM with at least four available vCPUs, a full Git clone, the [build dependencies](../README.md), python3-redis, iproute2 and util-linux. The trusted benchmark script uses sudo to build a private network namespace and run the isolated test programs. It builds HEAD and 0.9.0 at 9759f52, then verifies the pinned Redis and Valkey downloads by checksum.

~~~sh
bash benchmarks/ubuntu.sh /tmp/serial-read-results single
~~~

[Network driver](network_reads.py) · [Hosted job](../.github/workflows/read-cost.yml) · [Quorum and storage limits](../CLUSTER.md#storage-stalls-in-0100)
