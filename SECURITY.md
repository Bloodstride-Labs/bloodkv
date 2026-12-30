# Trust boundary

Run as an ordinary account in a private development environment. BloodKV binds only IPv4 loopback. Anyone able to reach that listener can read, write or delete all keys and request a snapshot. There is no authentication, TLS, authorization or tenant isolation. Do not expose or forward the port. Use synthetic data and keep secrets outside the process.

Only enable snapshots inside a dedicated, mode-0700 directory. The snapshot, lock and pending files must belong to the same trusted user. Do not use symlinks, network filesystems or a shared directory. Snapshots are plaintext. The loader validates record framing and sizes. It cannot detect every possible change to an otherwise valid record.

If the process or machine fails, changes after the last successful SAVE can be lost. Do not rely on this cache as the only copy of important data. The implementation has no replication, failover, point-in-time recovery, or append-only log.

Report suspected vulnerabilities privately to the [maintainer](https://github.com/harshitgupta31415) with the affected commit and a minimal synthetic example.
