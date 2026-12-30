# Trust boundary

Run as an ordinary account in a private development environment. BloodKV binds only IPv4 loopback. By default anyone able to reach that listener can read, write or delete all keys and request a snapshot. Set --password-file to require AUTH on every connection. The single shared password gives full access. There is no TLS, per-user authorization, brute-force protection or tenant isolation. Do not expose or forward the port. Use synthetic data and keep secrets outside the process.

Use a private password file with 16 to 256 bytes and no group or other permissions. The server loads it once. Restart with a new file to rotate it. Avoid passing credentials in command arguments. A local administrator or debugger can read process memory. The password comparison uses the system OpenSSL library.

Only enable snapshots inside a dedicated, mode-0700 directory. The snapshot, lock and pending files must belong to the same trusted user. Do not use symlinks, network filesystems or a shared directory. Snapshots are plaintext. The loader checks record framing and sizes, and verifies CRC32 for version 2 snapshots. This detects accidental corruption. It cannot authenticate a snapshot. Legacy version 1 files lack a checksum.

If the process or machine fails, changes after the last successful snapshot can be lost. Do not rely on this cache as the only copy of important data. The implementation has no per-write durability, replication, failover, point-in-time recovery, or append-only log.

Report suspected vulnerabilities privately to the [maintainer](https://github.com/harshitgupta31415) with the affected commit and a minimal synthetic example.
