# Trust boundary

Run as an ordinary account in a private development environment. BloodKV defaults to IPv4 loopback. By default anyone able to reach that listener can read, write or delete all keys and request a snapshot. Set --password-file to require AUTH on every connection. The single shared password gives full access. There is no per-user authorization, rate-limited login, client certificate authentication or tenant isolation. Do not expose or forward the port to untrusted networks. Use synthetic data and keep secrets outside the process.

Use a private password file with 16 to 256 bytes and no group or other permissions. The server loads it once. Restart with a new file to rotate it. Avoid passing credentials in command arguments. A local administrator or debugger can read process memory. The password comparison uses the system OpenSSL library.

## Transport

Use TLS and a separate trusted network boundary for nonlocal traffic. The server requires a password and a matching TLS key pair to bind beyond 127.0.0.1. It rejects wildcard binding. Verify the certificate chain and DNS name with --tls-ca and --tls-name on the CLI. Replicas likewise require a CA file and verify the upstream identity. Keep PEM keys and passwords outside source control, rotate them by restarting the service, and restrict file permissions and directory access. Password authentication by itself does not encrypt traffic.

## Storage

Only enable snapshots inside a dedicated, mode-0700 directory. The snapshot, lock and pending files must belong to the same trusted user. Do not use symlinks, network filesystems or a shared directory. Snapshots are plaintext. The loader checks record framing and sizes, and verifies CRC32 for version 2 snapshots. This detects accidental corruption. It cannot authenticate a snapshot. Legacy version 1 files lack a checksum.

If the process or machine fails, changes after the last successful snapshot can be lost. Do not rely on this cache as the only copy of important data. Append-only mode syncs each applied mutation before a successful reply. A disconnected caller can have an ambiguous outcome. Protect the journal, lock, temporary files, source marker and backups as sensitive plaintext. Log records can contain overwritten and deleted values. Checksums detect accidental corruption but do not authenticate files.

## Asynchronous replication

The primary must opt in to exporting its journal. Any authenticated user on that listener can access the journal, including historical values. Restrict access to trusted peers and clients. A replica uses the same password as its upstream. This is asynchronous, single-primary replication. Writes may be absent on the replica after a failure. Clients can receive stale reads during outages. This implementation has no automated failover or split-brain prevention. Do not reuse a replica file with a different upstream. Keep independent backups.

## Three-voter mode

Cluster mode requires TLS, a shared peer key and a separate client password. Membership is fixed. Use the same membership file with unique host and port pairs and a different node ID for each voter. The internal protocol checks TLS server identity, the membership and the peer secret. Compromise of a voter or peer credential can compromise the entire cluster. Clients must not have the peer key. Use isolated private networks, firewall rules and separate hosts. This is a crash-fault model and does not protect against malicious voters.

An isolated voter cannot serve confirmed data operations. Process status and INFO remain diagnostic only. An uncertain write may be present after failover. Read [the recovery limitations](CLUSTER.md#recovery-and-operations) before operating a cluster. No external review or formal verification has been completed.

Report suspected vulnerabilities privately to the [maintainer](https://github.com/harshitgupta31415) with the affected commit and a minimal synthetic example.

## Local peer visibility

For all-loopback membership, 0.8.0 can use same-UID Unix sockets with TLS and verify live follower state through a local kernel record lock. A process must be able to read the peer's Linux process state and open its quorum lock read-only. Do not loosen process or filesystem protections to enable the optimization. Keep membership, credentials and voter directories under a single trusted administration. Do not rely on TCP filtering to partition voters sharing a network namespace with a local peer path. Use --peer-tcp on every voter to require TCP. [Eligibility, revocation and limitations](CLUSTER.md#read-confirmation-in-080) describe the protocol.

## Voter upgrade safety

Do not mix 0.4.0 and 0.5.0 voter binaries. Follow the [offline migration steps](CLUSTER.md#upgrade-from-040). Corrupt or incomplete voter logs must fail closed. Never apply the standalone recover-aof command to quorum state. Connection reuse keeps authentication and roster validation on every peer frame. Each reply is consumed before sending another message to the same peer.
