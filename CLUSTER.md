# Three-voter clusters

BloodKV 0.4.0 adds an experimental fixed-membership mode with automatic leader election and synchronous replication. A leader requires its own durable log entry and a durable acknowledgement from at least one of two other voters before replying to a successful mutation. A third node may lag. This is a separate mode from standalone append-only files and the asynchronous --replica-of protocol.

Use trusted, private test systems. The implementation follows the election, replication and current-term commit rules in [Raft](https://raft.github.io/raft.pdf). It has not had an independent consensus or security review. The tests use separate processes and simulated partitions on one Linux machine. There is no supported live membership change, import of an existing standalone database, or recovery from loss of a majority of the durable stores.

## Upgrade from 0.4.0

Version 0.5.0 changes voter storage. It does not change the standalone snapshot or append-only formats. **Plan a full cluster outage.** A mixed-version cluster or in-place binary rollback is unsupported.

1. Quiesce applications. Confirm that all three voters agree on the leader and commit index. Stop every voter and keep a consistent offline backup of all original data directories, member configuration and credentials.
2. With 0.5.0 installed, run `bloodkv migrate-cluster /absolute/path/to/members.json 1` inside the original voter 1 directory. Use the original IDs 2 and 3 in the other directories. The process locks each store, validates the old records and replaces its state pointer only after writing the new format. Do not run init-cluster again.
3. Restart all three with their existing IDs and credentials. Verify state through the cluster-aware CLI. Restore application traffic only after checking expected values, expirations and failover.
4. If migration fails before resuming writes, stop the services and restore the complete 0.4.0 backup with the matching binaries. A pre-upgrade backup cannot contain later writes. Never roll back a single active voter from an old copy.

Test a copy first with [the offline migration test](tests/upgrade.py). Run it from the 0.5.0 checkout with `/usr/bin/python3 tests/upgrade.py /path/to/bloodkv-0.4.0`. It uses disposable data and an authentic earlier executable.

## Durable acknowledgements

Each voter stores an atomic checkpoint and a chained, length-delimited write-ahead log in quorum/state. A follower syncs an entry before sending a positive response. The leader sends append requests to both followers, overlaps its own disk flush with theirs and checks both term and index. It requires its own durable copy and a fresh durable majority. The entry contains the final key effects and absolute deadlines.

The commit index in memory can be ahead of its persisted watermark. This index is recorded with the next append, on an idle leader heartbeat, or in a state checkpoint. A successful mutation never waits for a future flush of its **data**. On recovery, a voter applies only the confirmed prefix. A newly elected leader commits a current-term barrier before serving reads. A missing reply still leaves an ambiguous result.

Up to eight small, complete requests received from separate clients in the same poll cycle may share one log entry. Each observes earlier operations in that group. A changed key is recorded once with its final state. Replies stay buffered until consensus. No artificial batching delay is used. Cluster GET needs fresh evidence from a second voter. The 0.8.0 local path can inspect a live published lock for this check. See the [replicated measurements](benchmarks/DURABLE.md).

## Run three local voters

For this demonstration install the Ubuntu package, Python 3 and OpenSSL, then use a new private directory as an ordinary user. The standalone CLI is also available from the extracted build. Use a different, random group identifier for every independent cluster.

~~~sh
umask 077
mkdir cluster-demo && cd cluster-demo
openssl rand -hex 32 > client.secret
openssl rand -hex 32 > peer.secret
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost \
  -addext subjectAltName=DNS:localhost -keyout demo.key -out demo.crt
python3 - <<'PY'
import json, secrets
members = [{"host":"127.0.0.1","port":p,"name":"localhost"} for p in (6381,6382,6383)]
with open("members.json","x") as out:
    json.dump({"group":secrets.token_hex(16),"voters":members},out)
PY
for id in 1 2 3
do
  mkdir "voter-$id"
  (cd "voter-$id" && bloodkv init-cluster ../members.json "$id") || exit 1
done
~~~

The order in members.json defines IDs 1, 2 and 3. Run init-cluster **once per new voter**. Never initialize a replacement empty store over a lost or damaged one. Keep the same voter directory and ID on every restart. The current directory holds a private quorum directory with voter state, a process lock, durable records and compacted images.

Run this block from cluster-demo in three terminals, changing id to 1, 2 and 3 respectively. For a local demo all three share the temporary certificate. On separate hosts, use separate private keys, a trusted CA, and a matching certificate name for each member.

~~~sh
id=1
cd "voter-$id"
bloodkv serve --cluster ../members.json --node "$id" \
  --tls-cert ../demo.crt --tls-key ../demo.key --peer-ca ../demo.crt \
  --password-file ../client.secret --peer-key-file ../peer.secret
~~~

In a fourth terminal, from cluster-demo, use the cluster-aware CLI.

~~~sh
kv() {
  bloodkv-cli --cluster members.json --tls-ca demo.crt --password-file client.secret "$@"
}
kv SET progress saved
kv GET progress
kv INFO replication
~~~

Stop the process reported as master. Keep the other two running. After the election, run `kv GET progress` and `kv INCR visits`. Restart the old process with its original command and existing directory. It should follow the new leader and catch up automatically. Keep the voter secret off client machines.

## Client and failure behavior

- The client probes for a current leader using verified TLS. Discovery probes retry for up to 12 seconds on a monotonic clock. An in-flight TLS or socket timeout can add to that interval. It sends the requested command once. It never replays a mutation after a lost response.
- A direct connection to a follower returns MOVED for data access if the leader is known. An election or loss of quorum can return CLUSTERDOWN. An ambiguous post-append failure returns TRYAGAIN or a disconnect. Reconcile application state before retrying a non-idempotent write such as INCR.
- Direct INFO replication returns local role, leader ID, term, committed index, last log index and snapshot index. A role observation may be stale. PING is a liveness check. Neither assertion guarantees an active voting majority.
- Cluster reads require a fresh observation of a majority. Leaders do not rely on an unexpired local-clock lease. Uncommitted changes are discarded from the serving state on acknowledgement failure. A later legitimate leader may still commit the entry, so an unknown result is not a rollback guarantee.
- Votes and terms are durable before a positive reply. The commit watermark is checkpointed as described above. Elections include a pre-vote and a current-term barrier entry. The leader periodically confirms authority, and an unavailable member does not count toward quorum. The election timeout is randomized from 2.4 to 4 seconds. Discovery, disk flush and network delays can make observed failover longer.
- Committed effects contain final values and absolute expiry deadlines. Keep member clocks synchronized. Cluster mutation requests are limited to 256 KiB. The standalone payload budget and key count limit still apply. The cluster manages its own log and checkpoints. Do not pass --appendonly, --snapshot, --replica-of or --allow-replication in this mode.
- A checkpoint is published after 256 committed entries. A lagging voter can install an image in bounded chunks, then resume normal replication. Reads and writes can pause during catch-up. The current implementation uses blocking peer calls with short timeouts and is intended for private, low-latency networks.

## Recovery and operations

Put each voter on independent storage. Monitor storage space, time synchronization, certificate expiry, leader changes, commit lag, client errors and latency. Use separate failure domains before evaluating host failure. For planned maintenance stop one voter at a time, retain its full directory and wait for catch-up before touching another.

A corrupt voter, a truncated log or a reordered configuration should refuse startup. Preserve the files and request operator review. Do not edit term, vote or commit metadata. Do not copy one voter's identity into a second running instance. If two voters are unavailable, restore those original voters with intact state before resuming writes. Quorum replication does not replace backups. Take consistent offline backups of complete voter directories and keep configuration and credentials separately protected.

## Client discovery in 0.5.1

Version 0.5.1 keeps the 0.5.0 voter format and server protocol. It extends the CLI discovery window to cover more than one election interval. Use the same upgrade instructions for a 0.4.0 cluster. The published durable timings cover direct requests to a leader running 0.5.0.

## Validation

Run from the checkout after building. The partition test requires a disposable VM and creates its interfaces only in a new network namespace.

~~~sh
/usr/bin/python3 tests/cluster.py
/usr/bin/python3 tests/quorum_fault.py
/usr/bin/python3 tests/voter_wal.py
/usr/bin/python3 tests/quorum_recovery.py
sudo unshare -n /usr/bin/python3 tests/partition.py
~~~

[Cluster transitions](quorum.blood) · [Peer protocol](quorum_rpc.blood) · [Durable state](quorum_log.blood) · [Voter log](quorum_wal.blood) · [Group commit](group_commit.blood) · [Checkpoints](quorum_snapshot.blood) · [Client routing](cluster_client.blood)

## Serial polling in 0.10.1

The TCP scheduler measures the gap between completing a response and readiness for the next request. A shorter observation is used immediately. A longer one contributes one quarter of the new estimate. The socket set can wake an interruptible wait early. An arrival during the timed wait reduces the next sleep, with a larger wakeup margin on the leader. Both roles cap the sleep portion at 135 µs, cap active waiting and reset the estimate after a gap longer than one millisecond. The read proof, journal flush and election rules are independent of this scheduling decision. Explicit modes and the co-located kernel path retain their existing behavior.

For a longer test with one replica offline, run `python3 tests/degraded.py --count 3072` from a built checkout on a disposable Linux machine. This exercises a delayed follower checkpoint with forced TCP peers and checks rejoin, leader loss and cold recovery. The trace lives in a temporary test directory. Use a separate machine or store for any concurrent load. Never point the fixture at an existing database.

## Compact TCP confirmations in 0.11.0

On the TCP path a leader can send an authenticated empty append with the optional payload `read/1`. This passes the same peer credential, membership, term and prefix checks as a full heartbeat. A compatible voter that has applied this exact current-term prefix can reply with `R1` in the status field. The incoming stream is then bound to the sender, term and log index. An ordinary success confirms the current request but keeps full messages on that connection for this prefix. A client AUTH or a second TLS connection cannot borrow the binding.

For each new serial GET the leader sends `BKV.R1` with the term and index on this stream after admission. The voter checks the complete frame, live role and sender, term, applied and committed log, flush state and absence of a snapshot transfer. The ordinary response still carries the matching term and prefix. Exactly one RPC may be outstanding per voter link. A reconnect or prefix change requires a fresh negotiation. No time-based lease, vote reuse or additional client pipeline is involved. The normal write and checkpoint paths keep the existing durable majority rules.

The leader reports the following cumulative counters in `INFO replication`.

- `rpc_read_checks` counts successful read barriers that used network replies.
- `compact_read_checks` counts those confirmed with negotiated short requests. A full negotiation is excluded.
- `probe_request_bytes` sums intended RESP bytes for optimized probes, including negotiation, full probes, grouped probes and failed attempts. It excludes TLS, TCP, replies, routine heartbeats and catch-up. Compare counter differences on a stable, isolated leader.
- Check `local_read_checks`, `pipeline_gets` and `pipeline_groups` for changes when validating a serial run.

Use a temporary Linux test machine after building the binaries. The optional previous executable must be a trusted 0.10.2 build. Tests use temporary stores, TLS certificates and credentials.

~~~sh
python3 tests/read_binding.py
python3 tests/read_binding.py --previous /path/to/0.10.2/bloodkv
EPOCHS=4 python3 tests/live_reads.py --peer-tcp
~~~

The [binding test](tests/read_binding.py) checks fragmentation, stale prefixes, client isolation and loss of the last reachable follower. The [continuous read test](tests/live_reads.py) pauses leaders during concurrent reads and updates. This checks observed executions and does not constitute a consensus proof.

## Disk exhaustion in 0.10.2

If a voter runs out of space after writing part of a new entry, it rolls back only its own incomplete append. The observed file length must match the known starting size plus the exact number of bytes written. The voter tries to sync that rollback and stops without acknowledging the operation. Other voters can progress if a durable majority remains available. With only one functioning voter, clients must reconcile unknown write outcomes after recovery.

Restore space, preserve the current files and restart the failed voter. Check that its commit index catches up before returning it to service. A power cut during the append, a failed rollback, a damaged prefix or a complete record followed by a sync error are separate failure modes. Startup still checks the full journal and refuses incomplete or corrupt records. Never manually trim a voter file or reinitialize an existing member to bypass validation.

Run `sudo unshare -m -n --propagation private bash -ec 'ip link set lo up && python3 tests/space.py'` in a disposable Linux VM with the test dependencies. This fills private 8 MiB tmpfs mounts, exercises one and two unavailable followers and checks recovery after releasing space. It tests allocation failure and process restarts. Use the separate power test to exercise persistence.

## Storage stalls in 0.10.0

After the leader flushes its own entry it observes all contacted followers together using a single monotonic deadline. For the first 500 ms it collects available acknowledgements. If no voter has confirmed the required prefix, pending requests may continue up to 1.6 seconds total after the local flush. This is below the minimum 2.4-second election interval. It is a response budget, not an end-to-end request timeout. Connecting, transmitting, local storage, catch-up and scheduler delays can take additional time.

The leader checks response framing, success, term and the acknowledged log prefix. A higher term forces a step-down. Partial TLS responses never count. Expired or malformed responses close the link before any subsequent RPC. No client mutation is replayed. A read immediately after compaction can advance a follower's committed prefix and cause a snapshot write, so it uses the same bounded acknowledgement collector until the checkpoint is announced.

Inspect `INFO replication` for `extended_ack_waits` (rounds that needed the extra window) and `expired_acks` (pending links discarded at the end of a round, including cancellation). Rising values warrant investigation of storage and network delays. A timeout never counts as success. A missing reply or TRYAGAIN can still mean a mutation reached durable storage. Check the outcome before retrying.

Run `python3 tests/storage_stall.py` on a disposable Ubuntu machine with strace and python3-redis. One voter is offline. The other delays a real journal flush or checkpoint sync. The test checks the leader term, two log positions and retained state across restart. An intentionally late reply must be refused and the next operation must use a fresh connection. [Test source](tests/storage_stall.py).

### Reproducing pressure and recovery

In 0.9.0, with one voter down, delaying the remaining follower's first checkpoint sync by 850 ms caused a lost majority on increment 254. Delaying the journal flush could give an unknown outcome. The new test in 0.10.1 kept the original term during the 850 ms pauses. A separate 2.2-second stall exceeded the response budget. The leader stepped down and reported an unknown outcome. The test checks a different write after recovery to detect reuse of an expired reply.

On a disposable Linux system with the dependencies above, run the following from the repository root after building. The five-minute cart test uses eight concurrent clients and a separate three-voter group. Neither command uses an existing store.

~~~sh
python3 tests/degraded.py --count 3072
ENGINE="$PWD/out/bloodkv" python3 tests/cart_load.py
~~~

On WSL2 with both tests running concurrently, [the degraded group](tests/degraded.py) completed 3,072 increments, crossing 12 checkpoints with four injected 850 ms pauses. The leader stayed in term 1. The absent voter rejoined, then the group passed replacement and cold restart checks. [The cart workload](tests/cart_load.py) completed 58,624 multi-key updates in five minutes. It checked the latest 64 carts per client, including receipts and totals, after failover and again after full restart. These are recovery checks on one machine. The workload counts are specific to that run. A lost majority, persistent I/O errors or longer stalls can still stop progress.

## TCP reads in 0.9.0

All non-loopback memberships use TCP. Set `--peer-tcp` on all voters to disallow the local transport entirely. TLS, host verification, separate client and peer secrets, fixed membership and the durable write majority are unchanged.

On the leader, a complete single GET needs one new confirmation. For a pipeline the leader first finds a contiguous prefix of up to 512 complete GETs. Only requests present before confirmation can share the result. An incomplete request, malformed header, different verb or mutation ends the prefix. Responses are produced in order and never use that proof again. Large already-readable TLS records may be drained together within a four-record limit. There is no timer that waits for a pipeline to fill. An authenticated empty append can carry a batch scheduling hint. This lets the follower sleep between batches. The hint never advances a log, changes the expected response or counts as a vote. Network fragmentation or larger batches can require more confirmations. Reply and aggregate queue limits still apply.

Requests already waiting on multiple connections can share a read barrier when they are all reads. Mixed write groups retain the eight-request limit. A read barrier is separate from a transaction. There is no atomicity promise across an entire pipeline.

For high latency or asymmetric links the leader prefers a responsive caught-up peer. It maintains a smoothed elapsed time per voter, tries the other voter after a slow response and periodically samples another eligible path when confirmations stay slow. Timings affect order only. A skip, failed read or timeout can never count as confirmation. A new election resets the preference. Heartbeats and writes still reach all available voters.

Read `INFO replication` to inspect `rpc_read_checks`, `local_read_checks`, `last_rpc_voter`, `pipeline_groups` and `pipeline_gets`. Successful RPC checks count logical barriers, not packets. Groups and GETs count admitted operations, including ones refused when a majority was missing.

[Continuous failover and offline credential rotation](tests/tcp_failover.py) runs with `sudo unshare -n python3 tests/tcp_failover.py` inside a disposable VM. It uses throwaway certificates, suspends four successive leaders with readers active, checks monotone results and rejects the retired certificate and client password after a complete restart. The peer secret is replaced during the outage. This is not a live rotation protocol.

[Pipeline tests](tests/tcp_pipeline.py) include interrupted frames, writes, missing values, a 1,100-command stream and majority loss. [The delayed-voter test](benchmarks/slow_voter.py) uses a private bridge and a network emulator inside disposable namespaces. [Benchmark setup](benchmarks/TCP.md).

## Read confirmation in 0.8.0

Use `--peer-tcp` on every server to force the conventional TCP/TLS peer path. Client connections still use the configured TCP endpoint and TLS. When the membership contains any address other than exactly 127.0.0.1, the entire group uses the TCP peer path. This is the relevant path for separate machines. Read the [measurements and transport controls](benchmarks/LOCAL.md) before choosing a deployment.

### Same-host behavior

The default enables a local peer path only for an all-loopback roster on supported Linux storage. Each process has a private store. Peers connect over a Linux abstract Unix socket in their network namespace. Both ends check the effective UID and use the same TLS verification, membership and Raft credentials as on TCP. The auxiliary endpoint accepts only peer requests. If opening the local connection fails, the server attempts TCP. A TLS failure after connecting fails the RPC.

For an eligible read the leader can independently inspect the second voter's current state in the same kernel. This removes one round trip on a stable local prefix. It does not give a reader a time-based lease. Every independent request or ready group requires a fresh observation after admission.

1. Before admitting local observations the leader must have a current-term committed and applied log with no pending flush. An authenticated empty append on the same connection must have confirmed the matching term and index.
2. A follower can publish only when it has applied the complete committed prefix, the last log term is current, there is no pending flush or snapshot reception, and a matching probe has established the leader. The publication is a Linux POSIX write lock on its private quorum/lock inode. The range encodes the term, leader, log index and voter identity. It is independent of the existing store ownership flock.
3. The follower withdraws that publication before dispatching any event or starting an election. Withdrawal failure stops the event loop. The kernel also drops process-associated locks on process exit. A voter cannot grant a new vote or modify its log while advertising the previous state.
4. The leader checks the peer process state and socket, then issues a new F_GETLK on the peer's inode. Only a conflicting write lock from that specific connection's kernel-reported PID, with the exact expected range, counts. This query is the point at which the read observes the voter. The leader processes requests on a single thread and serves the already-applied prefix. The lock's contents can change after the observation. No positive result is retained for a later read.
5. When the observation is unavailable or fails any check the leader uses its ordinary authenticated read protocol. A socket or peer failure does not count as a confirmation. If there is no majority, the request fails.

The local optimization requires Linux x86-64, an accessible peer process in /proc, and local ext-family, XFS, Btrfs or tmpfs storage. A tmpfs test verifies behavior only while that filesystem exists. Never use it as durable production storage. Overlay, restricted process visibility, different users or independent PID namespaces may prevent the local check. The Linux abstract socket name is scoped to the network namespace. Use `--peer-tcp` when network policy must mediate every peer packet. Protect all voters and stores under the same trust boundary. Other same-user processes are not treated as hostile.

The leader's `INFO replication` field `local_read_checks` counts successful local observations. A read group can share one observation. A steady local workload should increase the counter. An explicit TCP run should report zero. See [peer transport tests](tests/peer_transport.py), [the kernel check](local_read.blood), [Linux record locking](https://man7.org/linux/man-pages/man2/fcntl_locking.2.html) and [Unix socket credentials](https://man7.org/linux/man-pages/man7/unix.7.html).

### Polling and compatibility

The earlier [adaptive read policy](benchmarks/ADAPTIVE.md) remains available for packet-based confirmations. By default the local kernel path returns to blocking readiness after a successful observation. With `--read-spin-us 0` the server uses the blocking RPC path. Values from 1 to 500 request fixed polling and also use an RPC. The selection applies to each individual server. Use matching flags on every voter. Existing 0.5.x and 0.7.0 voter files keep their formats. Stop and back up all voters before testing an upgrade. Never launch a second group from copied stores while the original is live.

This optimization is experimental. It assumes trusted voters, a single coherent kernel for any participating local pair, private local inodes, valid Linux process metadata and no replacement of active store files. The separate-host mode does not infer anything from another machine's lock files. Neither mode has had an independent consensus review.

## Recovery and read checks

Run these only in a disposable Linux test environment with the server built, Python redis, OpenSSL, iproute2 and strace available.

~~~sh
TMPDIR=/dev/shm python3 tests/peer_transport.py
EPOCHS=4 python3 tests/live_reads.py
python3 tests/read_index.py
python3 tests/read_history.py --rounds 4 --count 256
python3 tests/disk_boundaries.py
python3 tests/snapshot_peak.py
sudo unshare -n python3 tests/partition.py --hold 60
~~~

- [Read index](tests/read_index.py) uses each scheduling mode, suspends both followers and checks the former leader after a replacement commits a new value.
- [Continuous reads](tests/live_reads.py) requires a supported local filesystem. Three clients repeatedly read while a writer pauses the leader, waits for election and advances a monotone value on the replacement. The check rejects any value below the latest acknowledgement known at invocation or below that client's prior successful value. Failures during failover are counted separately.
- [Read history](tests/read_history.py) orders completed operations on one non-expiring counter. It checks every pair of nonoverlapping intervals against the observed increment numbers and rejects a deliberately stale history. Leader changes occur between batches. Unknown outcomes after an in-flight failure require separate reconciliation.
- [Snapshot pressure](tests/snapshot_peak.py) nearly fills the 32 MiB standalone store with 64 binary values. It keeps 63 additional TLS clients connected with unfinished writes through six saves. It checks rejection, kills the process and validates every saved value after reopening. VmHWM is an observation for that workload, not a worst-case memory bound.
- [Storage boundaries](tests/disk_boundaries.py) discovers the actual file writes, syncs and renames on a disposable snapshot, append or rewrite. It repeats each case with an I/O error and a process kill, then reopens twice. This does not simulate a faulty controller or loss of the host page cache.
- [Partitions](tests/partition.py) disconnects a leader in a new, empty Linux network namespace. It then blocks one direction of peer traffic at a time while keeping direct clients connected. The hold value is in seconds for each one-way outage.
- The [three-guest experiment](tests/power/README.md) uses separate virtual kernels and ext4 disks for abrupt shutdown. Use BKV_TEST_CLOCK_STEP to vary guest wall clocks. Expiry requires synchronized time. The guests still share one physical host.
