# BloodKV

A key-value server and command-line client written in Blood. Use it to exercise Redis-style string commands, local caching, expiry and counters with an existing RESP2 client.

**Experimental 0.11.0 · Linux amd64 · Blood 0.0.25** · [Checks](https://github.com/Bloodstride-Labs/bloodkv/actions/workflows/verify.yml) · [Benchmarks](benchmarks/README.md) · [Trust boundary](SECURITY.md) · [Contributing](CONTRIBUTING.md)

## Single TCP reads and storage stalls

Version 0.11.0 negotiates shorter read requests on an authenticated TLS connection to a voter. A serial GET still waits for a new matching response. An older voter continues to receive full requests. The [read confirmation guide](CLUSTER.md#compact-tcp-confirmations-in-0110) covers compatibility, metrics and failure tests. Use [the comparison procedure](benchmarks/CONFIRM.md) to compare the new release with 0.10.2, Redis and Valkey. Smaller requests alone do not guarantee lower latency or CPU time.

Version 0.10.2 protects the previous voter journal prefix on a short append followed by a write error. Affected voters stop and require a restart after space is restored. See [disk exhaustion](CLUSTER.md#disk-exhaustion-in-0102).

Version 0.10.1 measures idle time separately from request processing to adjust TCP wakeups for short bursts, checks every serial GET against a new peer response and waits for delayed durable acknowledgements under a shared deadline. See [the single-read experiment](benchmarks/SERIAL.md) and [the recovery policy](CLUSTER.md#storage-stalls-in-0100). A network round trip to a second voter costs CPU and latency. The earlier pipeline numbers describe a different workload.

On the Ubuntu runner with 0.10.1, one outstanding 1 KiB GET over verified TLS used 68.18 µs of server CPU, with p95 of 54.97 µs and p99 of 74.80 µs. Versus 0.9.0 this reduced CPU per GET by 9% and both tail latencies by about 20% in that direct TLS test. Redis and Valkey led all three metrics. The redis-py and WSL2 results show different trade-offs. See [all four measurements](benchmarks/SERIAL.md#measured-results) before choosing a deployment.

## Earlier cluster performance

In the [Ubuntu TCP-only comparison](benchmarks/TCP_RESULTS.md), at 256 GETs per pipeline, BloodKV used 1.08 µs of server CPU per key. P95 and p99 for the entire direct TLS batch were 341 and 417 µs. All three were lower than Redis and Valkey in that test. Serial GET cost more CPU than both. Consult both client layouts and the WSL2 measurements before choosing a batch size. Each cluster used separate network namespaces on a single host.

BloodKV 0.9.0 groups complete, adjacent GETs already received from a TCP client. A pipeline can share one new majority check without changing the reply order. A serial request still needs its own confirmation. [Run the TCP comparison](benchmarks/TCP.md) and see [read grouping and follower selection](CLUSTER.md#tcp-reads-in-090) for the boundaries. Add `--peer-tcp` to each server to force TCP even for a local cluster.

### Earlier co-located measurements

On a [separate Ubuntu runner](benchmarks/HOSTED.md), default BloodKV 0.8.0 used 16.02 µs of server CPU per GET with a p95 of 52.16 µs and a p99 of 60.67 µs across 102,400 interleaved reads. All three figures were lower than Redis 8.12.2 and Valkey 9.2.2 in both runner layouts. These clusters placed all voters on one host.

[WSL2 measurements](benchmarks/LOCAL.md) show why host and test layout matter. The default used 71–79% less CPU per GET than 0.7.0 there. Its interleaved CPU per GET, p95 and p99 were lower than both references, but in the fresh-cluster run tail latency was higher than both and Redis used less CPU per GET.

[How confirmation works](CLUSTER.md#read-confirmation-in-080) explains the limits of the same-host optimization. The leader checks a live, revocable Linux lock held by a second voter for the matching term and applied log prefix. The normal authenticated RPC remains available on a miss. Use `--peer-tcp` on all voters to require peer traffic over TCP. Separate-host clusters use TCP automatically.

In the [three-node TLS comparison](benchmarks/DURABLE.md) with eight clients, BloodKV 0.5.0 handled 679 SETs, 891 increments and 762 eight-key MSETs per second at the median of six rounds. Each successful write required two durable copies. BloodKV led the tested write workloads and eight-client GET. At one client, quorum-confirmed GET took 0.453 ms at the median versus 0.249 ms on Redis and 0.253 ms on Valkey for local primary reads.

## Synchronous replication and automatic failover

Use [the three-voter guide](CLUSTER.md) for a TLS-only, fixed-membership cluster. A write needs durable confirmation from the leader and at least one other voter. An available majority can elect a replacement. If a voter loses contact with both peers, it cannot serve data reads or acknowledge writes. The cluster CLI discovers the leader and does not automatically resend a mutation after an uncertain result.

Use separate private directories. Configure a shared voter key distinct from the client password, per-member TLS certificates, and identical membership on every node. The single-host demonstration is for testing. This mode adds quorum round trips and disk flushes. The standalone numbers below do not measure its performance.

**Upgrade from 0.4.0** — Voter storage changed in 0.5.0. Read the [offline migration procedure](CLUSTER.md#upgrade-from-040) before switching binaries. Existing snapshot and standalone append-only modes keep their formats.

## Unpipelined GET

For standalone 0.3.0 on a shared WSL2 host, median throughput over 24 rounds was **85,753 GET/s** against **82,572 GET/s** for Valkey 9.2.2 with 20 clients and no pipelining. Both used in-memory operation without TLS or replication. [Results, raw data and limits](benchmarks/README.md).

## Start a local server

Download the bloodkv-linux-amd64 artifact from a successful main run, extract it on Ubuntu 24.04 and check the files.

~~~sh
sha256sum -c SHA256SUMS
sudo apt install ./bloodkv_0.11.0_amd64.deb
mkdir -m 700 cache-demo
cd cache-demo
bloodkv serve --port 6380 --snapshot cache.bkv
~~~

Run the server as an ordinary user. Installation starts no daemon. Leave out --snapshot for a memory-only cache. In another terminal, run the following.

~~~sh
bloodkv-cli SET language Blood EX 60 NX
bloodkv-cli GET language
bloodkv-cli INCR visits
bloodkv-cli MGET language visits missing
bloodkv-cli SAVE
redis-cli -h 127.0.0.1 -p 6380 GET visits
~~~

GET returns Blood until the key expires. INCR returns 1 for the first visit. SAVE persists overrides and absolute expiry times. Stop the process with Ctrl+C, then repeat the same server command in the same directory to reload the last snapshot. Manual mode discards any changes after the last successful SAVE on exit.

## Protect the local server

To require one shared password, stop the previous server and switch to an empty private directory. Run these commands as your regular user.

~~~sh
umask 077
openssl rand -hex 32 > password
bloodkv serve --snapshot cache.bkv --password-file password
~~~

In another terminal, use the same working directory.

~~~sh
bloodkv-cli --password-file password MSET host localhost port 6380
bloodkv-cli --password-file password MGET host port
bloodkv-cli --password-file password SAVE
~~~

The server accepts RESP2 AUTH with the password alone or the username default and the password. Login applies only to that connection. The password is kept out of the snapshot. Use this only on a trusted machine.

## Batch writes and recovery

MSET checks all keys and the final payload budget before applying any changes. Repeated keys take their last value. MSETNX writes nothing when a key already exists. A successful replacement clears the key's old expiry. Failed writes preserve existing values and TTLs.

SAVE writes a temporary file, syncs its contents, replaces the snapshot by rename and syncs the directory. New snapshots contain a CRC32 checksum. A 0.1.0 file is readable and is upgraded on the next SAVE. Keep an untouched copy before migration because older binaries cannot read the new format. To test a backup, start another instance from a copy in a separate private directory with a different port.

## Scheduled snapshots

The default is manual SAVE. To checkpoint changed data once a minute and flush pending changes on normal shutdown, run the following from the private data directory.

~~~sh
bloodkv serve --snapshot cache.bkv --save-every 60 --password-file password
~~~

Use LASTSAVE to get the Unix timestamp of the most recent successful save in this process. It starts at zero, including after loading an existing file. Intervals are whole seconds from 1 through 86,400. The event loop checks the monotonic clock after each poll. An idle poll can add up to about a second. A slow write pauses the server, so choose a directory and interval appropriate for the dataset.

The timer skips clean intervals. A failed checkpoint logs a warning, keeps the data dirty and retries at a later interval. In scheduled mode SIGTERM and Ctrl+C trigger one last checkpoint if needed. A failed final write returns exit status 1. SIGKILL, a machine crash or lost storage can still cost changes since the last successful save. This remains a cache with periodic snapshots.

## Append-only storage

Choose a new file inside a private directory on a local filesystem. The journal and snapshot modes are mutually exclusive. The default remains memory only.

~~~sh
bloodkv serve --appendonly changes.aof --password-file password
~~~

A single mutation produces one checksummed record of the affected keys, resulting values and absolute deadlines. A batch stays one record. Before sending a success reply, the server writes the record and calls fsync. A storage error stops the server before it acknowledges the affected request. A lost reply can still mean a committed write. Reconcile before retrying a non-idempotent operation like INCR.

Run `bloodkv-cli --password-file password AOFINFO` for the generation and byte count. Use REWRITEAOF for a manual compact rewrite. The server automatically rewrites before a record would exceed the 96 MiB journal cap. Rewrites and sync calls can pause request handling. Budget additional memory and disk for the old and replacement data. The [journal format](journal.blood) is specific to BloodKV.

### Recover an interrupted append

1. Stop the service and back up its directory. Keep the backup private.
2. If startup rejects a torn final record, run `bloodkv recover-aof changes.aof recovered.aof` from the store directory. The output must be a fresh filename.
3. Start an isolated instance with the new log. Check its data and deadlines against the last confirmed application state before switching clients.

The tool preserves the source, validates the complete checksummed prefix and discards only an incomplete tail. It refuses complete records with a checksum mismatch. It cannot repair arbitrary corruption or prove that the source has not been modified.

## TLS and asynchronous replication

Both the CLI and server use the system OpenSSL library with TLS 1.2 or later. The server uses one protocol per listener. A plaintext connection cannot be upgraded on a TLS listener. Use a trusted certificate chain and keep its PEM private key owner-only.

The following development example uses two loopback ports. In a fresh private directory, create a temporary localhost certificate and a shared test credential. Keep the files outside the repository.

~~~sh
umask 077
openssl rand -hex 32 > password
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost \
  -addext subjectAltName=DNS:localhost -keyout local.key -out local.crt
bloodkv serve -p 6380 --appendonly primary.aof --allow-replication \
  --tls-cert local.crt --tls-key local.key --password-file password
~~~

Start the read-only replica from another terminal in the same private test directory.

~~~sh
bloodkv serve -p 6381 --appendonly replica.aof --replica-of 127.0.0.1:6380 \
  --upstream-ca local.crt --upstream-name localhost \
  --tls-cert local.crt --tls-key local.key --password-file password
~~~

Use a third terminal to write, check progress and read a value.

~~~sh
bloodkv-cli -p 6380 --tls-ca local.crt --tls-name localhost --password-file password SET demo ready
bloodkv-cli -p 6381 --tls-ca local.crt --tls-name localhost --password-file password INFO replication
bloodkv-cli -p 6381 --tls-ca local.crt --tls-name localhost --password-file password GET demo
~~~

Reads are eventually consistent. Wait for the link to be up and the replica offset to catch up before expecting the new value. A new replica returns LOADING until the first validated synchronization. If a later connection fails, it continues serving its last applied state and reports a down link. PING indicates liveness only.

The [replica receiver](replica.blood) pulls complete journal suffixes over authenticated TLS, retries after disconnect, and performs a full replacement on generation changes. Primary acknowledgement does not wait for a replica. The --replica-of mode has no automatic promotion or synchronous quorum. For synchronous writes and automatic promotion use a new [three-voter cluster](CLUSTER.md). Neither mode implements Redis PSYNC. Keep the replica log and its .source marker together. An existing independent journal cannot be used as a replica target. Use separate identities, directories and certificates for separate hosts.

For a private IPv4 network, --bind accepts a specific server address and --host selects a CLI destination. Outside the default 127.0.0.1 address, the server requires both a certificate and a password file. Use --tls-name and --upstream-name for the DNS identity on the certificate. Do not expose the service publicly. Read [SECURITY.md](SECURITY.md) before enabling remote traffic.

## Command support

| Use | Commands |
| --- | --- |
| Connection | PING, ECHO, QUIT, SELECT 0, AUTH |
| String values | GET, GETDEL, MGET, MSET, MSETNX, SET with EX or PX and NX or XX |
| Key management | EXISTS, DEL, DBSIZE |
| Integers | INCR, DECR, INCRBY, DECRBY with signed 64-bit bounds |
| Expiry | EXPIRE, PEXPIRE, PERSIST, TTL, PTTL |
| Persistence | SAVE, LASTSAVE, optional scheduled and shutdown checkpoints, AOFINFO, REWRITEAOF |
| Replication | INFO replication, read-only follow mode |

[RESP2](https://redis.io/docs/latest/develop/reference/protocol-spec/) arrays of bulk strings support binary values, split frames and pipelining. Use a RESP2 client and disable transaction wrapping on pipelines. The CLI accepts shell arguments and prints raw values separated by newlines. It displays missing keys as (nil). It can also query a compatible local Redis endpoint with -p PORT.

The server accepts up to 64 simultaneous connections with a five-minute idle timeout. One frame may contain 128 arguments and up to 1 MiB. Keys are at most 64 KiB and values at most 512 KiB. The 32 MiB payload budget and 100,000-key cap exclude allocator overhead and socket buffers. The event loop limits retained queued input and output to 16 MiB across all clients. It may close connections on overload. Allocations while processing a request, kernel buffers and snapshots require extra memory. A lost reply does not imply a write failed. Expiry is checked on reads and swept on capacity pressure, DBSIZE and SAVE. A snapshot pauses the single event loop while writing.

No RESP3, Redis replication protocol, transactions, eviction policies, Pub/Sub, scripting, collections or Redis RDB support. Use only in a trusted private environment. BloodKV is independent of Redis.

## Build and verify

~~~sh
sudo apt install build-essential clang lld libssl-dev zlib1g-dev openssl curl ca-certificates redis-server redis-tools python3-redis
sh scripts/compiler.sh
export PATH="$PWD/build/toolchain:$PATH"
sh scripts/build.sh
/usr/bin/python3 tests/interop.py
/usr/bin/python3 tests/recovery.py
/usr/bin/python3 tests/pressure.py
/usr/bin/python3 tests/checkpoints.py
/usr/bin/python3 tests/tls.py
/usr/bin/python3 tests/aof.py
/usr/bin/python3 tests/replication.py
bash tests/load.sh
sh scripts/package.sh
~~~

The [cluster guide](CLUSTER.md#validation) lists the election, recovery, disk fault and network-partition tests.

In a disposable Ubuntu VM, `sudo bash tests/storage.sh` mounts a temporary 2 MiB filesystem in a private mount namespace. It runs the cache as an unprivileged account, tests lost write permission and disk exhaustion, then verifies the previous snapshot after a forced stop.

The interoperability suite launches temporary servers on independent loopback ports. It compares command replies with Redis, checks both CLIs, splits binary requests across writes, pipelines 6,000 operations across twelve clients and reopens a saved database. The load check uses redis-benchmark with 20 clients and pipeline depth 16 and checks the final 250,000 increments. Its CONFIG probe warns because this server does not implement CONFIG.

[Protocol](protocol.blood) · [Event loop](net.blood) · [Store](store.blood) · [Snapshot format](disk.blood) · [CLI](main.blood)
