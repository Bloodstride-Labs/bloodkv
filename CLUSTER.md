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

Up to eight small, complete requests received from separate clients in the same poll cycle may share one log entry. Each observes earlier operations in that group. A changed key is recorded once with its final state. Replies stay buffered until consensus. No artificial batching delay is used. Cluster GET still requests a fresh confirmation from a second voter. See the [replicated measurements](benchmarks/DURABLE.md).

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
- Cluster reads ask a fresh majority for confirmation. Leaders do not rely on an unexpired local-clock lease. Uncommitted changes are discarded from the serving state on acknowledgement failure. A later legitimate leader may still commit the entry, so an unknown result is not a rollback guarantee.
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

## Read latency in 0.7.0

Start voters with the normal command. The default now adapts to recent read activity. You can still request the 0.6.0 blocking behavior with `--read-spin-us 0`, or specify 1 through 500 microseconds for a fixed active polling window. These are server options only. Use the same configuration on all voters so the behavior is predictable after failover. There is no voter format change since 0.5.0.

The leader sends an authenticated, empty AppendEntries request after it has a complete client GET. The fast path reuses the encoding of a matching term, leader and committed log prefix. The follower compares the entire request including its credentials, verifies its current state and replies over TLS. Changes in term or index, split frames and interrupted connections take the general protocol path or fail closed. No vote is reused across independent reads. There is no clock-based read lease.

The default returns to a blocking wait after an idle gap. Reads or eligible peer confirmations up to 1 ms apart activate bounded polling. The last spacing selects a window from 150 to 450 µs. The leader checks for an incoming vote for up to 200 µs before using its existing bounded TLS read. In an active burst the follower starts with an interruptible wait of 48 or 65 µs, included in the window. These are scheduling targets, not latency guarantees. Polling always includes the entire descriptor set. A follower can use an interruptible [ppoll](https://man7.org/linux/man-pages/man2/poll.2.html) wait before actively polling. [PR_SET_TIMERSLACK](https://man7.org/linux/man-pages/man2/PR_SET_TIMERSLACK.2const.html) sets timer slack for the cluster server thread. If this operation fails, the default falls back to blocking. It does not change the host timer configuration. Scheduling parameters are independent of the quorum checks, election deadline and socket timeout.

A busy reader can use more CPU than blocking mode. Review [the comparison](benchmarks/ADAPTIVE.md) before selecting a mode on a shared server. The [earlier fixed-window test](benchmarks/READS.md) documents the original setting.

## Recovery and read checks

Run these only in a disposable Linux test environment with the server built, Python redis, OpenSSL, iproute2 and strace available.

~~~sh
python3 tests/read_index.py
python3 tests/read_history.py --rounds 4 --count 256
python3 tests/disk_boundaries.py
sudo unshare -n python3 tests/partition.py --hold 60
~~~

- [Read index](tests/read_index.py) uses each scheduling mode, suspends both followers and checks the former leader after a replacement commits a new value.
- [Read history](tests/read_history.py) orders completed operations on one non-expiring counter. It checks every pair of nonoverlapping intervals against the observed increment numbers and rejects a deliberately stale history. Leader changes occur between batches. Unknown outcomes after an in-flight failure require separate reconciliation.
- [Storage boundaries](tests/disk_boundaries.py) discovers the actual file writes, syncs and renames on a disposable snapshot, append or rewrite. It repeats each case with an I/O error and a process kill, then reopens twice. This does not simulate a faulty controller or loss of the host page cache.
- [Partitions](tests/partition.py) disconnects a leader in a new, empty Linux network namespace. It then blocks one direction of peer traffic at a time while keeping direct clients connected. The hold value is in seconds for each one-way outage.
- The [three-guest experiment](tests/power/README.md) uses separate virtual kernels and ext4 disks for abrupt shutdown. Use BKV_TEST_CLOCK_STEP to vary guest wall clocks. Expiry requires synchronized time. The guests still share one physical host.
