# BloodKV

A loopback key-value server and command-line client written in Blood. Use it to exercise Redis-style string commands, local caching, expiry and counters with an existing RESP2 client.

**Experimental 0.1.0 · Linux amd64 · Blood 0.0.25** · [Checks](https://github.com/Bloodstride-Labs/bloodkv/actions/workflows/verify.yml) · [Trust boundary](SECURITY.md) · [Contributing](CONTRIBUTING.md)

## Start a local server

Download the bloodkv-linux-amd64 artifact from a successful main run, extract it on Ubuntu 24.04 and check the files.

~~~sh
sha256sum -c SHA256SUMS
sudo apt install ./bloodkv_0.1.0_amd64.deb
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

GET returns Blood until the key expires. INCR returns 1 for the first visit. SAVE persists overrides and absolute expiry times. Stop the process with Ctrl+C, then repeat the same server command in the same directory to reload the last snapshot. Changes after SAVE are lost on exit.

## Command support

| Use | Commands |
| --- | --- |
| Connection | PING, ECHO, QUIT, SELECT 0 |
| String values | GET, MGET, SET with EX or PX and NX or XX |
| Key management | EXISTS, DEL, DBSIZE |
| Integers | INCR, DECR, INCRBY with signed 64-bit bounds |
| Expiry | EXPIRE, PEXPIRE, PERSIST, TTL, PTTL |
| Persistence | Explicit SAVE into a BloodKV snapshot |

[RESP2](https://redis.io/docs/latest/develop/reference/protocol-spec/) arrays of bulk strings support binary values, split frames and pipelining. Use a RESP2 client and disable transaction wrapping on pipelines. The CLI accepts shell arguments and prints raw values separated by newlines. It displays missing keys as (nil). It can also query a compatible local Redis endpoint with -p PORT.

The server accepts up to 64 simultaneous connections with a five-minute idle timeout. One frame may contain 128 arguments and up to 1 MiB. Keys are at most 64 KiB and values at most 512 KiB. The 32 MiB payload budget and 100,000-key cap exclude allocator overhead and socket buffers. Oversized replies close the connection. Expiry is checked on reads and swept on capacity pressure, DBSIZE and SAVE. A snapshot pauses the single event loop while writing.

No RESP3, authentication, replication, transactions, eviction policies, Pub/Sub, scripting, collections or Redis RDB support. Use only for trusted local workloads. BloodKV is independent of Redis.

## Build and verify

~~~sh
sudo apt install build-essential clang lld curl ca-certificates redis-server redis-tools python3-redis
sh scripts/compiler.sh
export PATH="$PWD/build/toolchain:$PATH"
sh scripts/build.sh
/usr/bin/python3 tests/interop.py
bash tests/load.sh
sh scripts/package.sh
~~~

The interoperability suite launches temporary servers on independent loopback ports. It compares command replies with Redis, checks both CLIs, splits binary requests across writes, pipelines 6,000 operations across twelve clients and reopens a saved database. The load check uses redis-benchmark with 20 clients and pipeline depth 16 and checks the final 250,000 increments. Its CONFIG probe warns because this server does not implement CONFIG.

[Protocol](protocol.blood) · [Event loop](net.blood) · [Store](store.blood) · [Snapshot format](disk.blood) · [CLI](main.blood)
