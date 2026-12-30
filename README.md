# BloodKV

A loopback key-value server and command-line client written in Blood. Use it to exercise Redis-style string commands, local caching, expiry and counters with an existing RESP2 client.

**Experimental 0.2.1 · Linux amd64 · Blood 0.0.25** · [Checks](https://github.com/Bloodstride-Labs/bloodkv/actions/workflows/verify.yml) · [Benchmarks](benchmarks/README.md) · [Trust boundary](SECURITY.md) · [Contributing](CONTRIBUTING.md)

## Start a local server

Download the bloodkv-linux-amd64 artifact from a successful main run, extract it on Ubuntu 24.04 and check the files.

~~~sh
sha256sum -c SHA256SUMS
sudo apt install ./bloodkv_0.2.1_amd64.deb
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

## Command support

| Use | Commands |
| --- | --- |
| Connection | PING, ECHO, QUIT, SELECT 0, AUTH |
| String values | GET, GETDEL, MGET, MSET, MSETNX, SET with EX or PX and NX or XX |
| Key management | EXISTS, DEL, DBSIZE |
| Integers | INCR, DECR, INCRBY with signed 64-bit bounds |
| Expiry | EXPIRE, PEXPIRE, PERSIST, TTL, PTTL |
| Persistence | SAVE, LASTSAVE, optional scheduled and shutdown checkpoints |

[RESP2](https://redis.io/docs/latest/develop/reference/protocol-spec/) arrays of bulk strings support binary values, split frames and pipelining. Use a RESP2 client and disable transaction wrapping on pipelines. The CLI accepts shell arguments and prints raw values separated by newlines. It displays missing keys as (nil). It can also query a compatible local Redis endpoint with -p PORT.

The server accepts up to 64 simultaneous connections with a five-minute idle timeout. One frame may contain 128 arguments and up to 1 MiB. Keys are at most 64 KiB and values at most 512 KiB. The 32 MiB payload budget and 100,000-key cap exclude allocator overhead and socket buffers. The event loop limits retained queued input and output to 16 MiB across all clients. It may close connections on overload. Allocations while processing a request, kernel buffers and snapshots require extra memory. A lost reply does not imply a write failed. Expiry is checked on reads and swept on capacity pressure, DBSIZE and SAVE. A snapshot pauses the single event loop while writing.

No RESP3, TLS, replication, transactions, eviction policies, Pub/Sub, scripting, collections or Redis RDB support. Use only for trusted local workloads. BloodKV is independent of Redis.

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
bash tests/load.sh
sh scripts/package.sh
~~~

In a disposable Ubuntu VM, `sudo bash tests/storage.sh` mounts a temporary 2 MiB filesystem in a private mount namespace. It runs the cache as an unprivileged account, tests lost write permission and disk exhaustion, then verifies the previous snapshot after a forced stop.

The interoperability suite launches temporary servers on independent loopback ports. It compares command replies with Redis, checks both CLIs, splits binary requests across writes, pipelines 6,000 operations across twelve clients and reopens a saved database. The load check uses redis-benchmark with 20 clients and pipeline depth 16 and checks the final 250,000 increments. Its CONFIG probe warns because this server does not implement CONFIG.

[Protocol](protocol.blood) · [Event loop](net.blood) · [Store](store.blood) · [Snapshot format](disk.blood) · [CLI](main.blood)
