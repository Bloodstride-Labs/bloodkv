# TCP-only cluster reads

[Measurements on both hosts and raw data](TCP_RESULTS.md) · [Recompute the tables](tcp_stats.py)

This experiment exercises three separate Linux network namespaces per engine plus a client on a private virtual Ethernet bridge. Every server has a separate IP, process and store. There is no external route. The setup uses one physical host and a shared kernel. It does not measure cross-machine, cross-region or WAN performance.

The driver checks that all three processes occupy distinct network namespaces, that their TCP connections use the private subnet, and that no local BloodKV socket is present. BloodKV runs with `--peer-tcp` on every voter. The test aborts on local checks, a term change or fewer new RPC confirmations than timed batches. Redis and Valkey use one slot owner and two replicas, with TLS and append-only storage. Their primary GET does not require a fresh voting majority. The comparison is of application calls with different read and election semantics.

## Workloads

- One client, one outstanding request or pipeline at a time. Depth 1 is a serial 1 KiB GET. Depths 64, 256 and 512 are pipelines of separate 1 KiB GETs. There is no MULTI or application-side value cache.
- The driver writes and checks 16 distinct binary records using [the replicated durability protocol](DURABLE.md). All results are checked for exact value and order. Setup, replication convergence and eight warmup calls per block are outside the timer.
- The wire client sends a prebuilt RESP2 request over a verified TLS connection and times through receipt of the complete expected byte count. It compares the full reply after timing. The redis-py client times execute_command or pipeline.execute, including command packing and response decoding. It compares the decoded records after timing.
- A latency observation measures the complete pipeline. It is never divided by depth. Server CPU per GET sums Linux process CPU time, including all threads of all three servers, and divides by the total number of completed GET commands. Core utilization instead divides that CPU time by wall time. Driver loop and verification costs count toward wall time and throughput. CPU excludes the driver.
- Each engine gets one CPU for the primary and one per replica. The client has a fourth CPU. The order rotates over a balanced four-configuration schedule. Only one cluster receives requests in a timed block. Other clusters may send heartbeats.

## Reproduce

Use an isolated Ubuntu 24.04 amd64 VM with at least four available vCPUs, network namespaces, iproute2, util-linux, openssl, python3-redis and the [Blood build dependencies](../README.md). Use a full Git clone and a trusted checkout. The harness creates network namespaces with sudo and runs only the specified test binaries. The script builds HEAD and 0.8.0, verifies the reference downloads by SHA-256 and refuses to overwrite results. Use a new output directory.

~~~sh
bash benchmarks/ubuntu.sh /tmp/bloodkv-tcp-results tcp
sudo unshare -n python3 benchmarks/slow_voter.py "$PWD/out/bloodkv"
python3 tests/tcp_pipeline.py
~~~

The second command requires a built checkout and the Linux netem scheduler. It adds 20 ms of outgoing delay to one follower inside its own temporary namespace and checks that the leader can select a different voter. A timeout does not count as a vote. The separate [network driver](network_reads.py) can also be used with your own server binary paths.

[Group admission](../read_pipeline.blood) · [Client and failure behavior](../CLUSTER.md#tcp-reads-in-090) · [Workflow](../.github/workflows/read-cost.yml)
