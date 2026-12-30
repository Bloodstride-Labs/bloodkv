#!/bin/bash
# Disposable loopback workload. Check the final count after the load client exits.
set -euo pipefail
cd "$(dirname "$0")/.."
port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
out/bloodkv serve -p "$port" &
server=$!
cleanup() { kill "$server" 2>/dev/null || true; wait "$server" || true; }
trap cleanup EXIT
sleep .2
kill -0 "$server"
test "$(out/bloodkv-cli -p "$port" PING)" = PONG
redis-benchmark -h 127.0.0.1 -p "$port" -t set,get -n 250000 -r 10000 -c 20 -P 16 --csv
redis-benchmark -h 127.0.0.1 -p "$port" -n 250000 -c 20 -P 16 --csv INCR counter
test "$(out/bloodkv-cli -p "$port" GET counter)" = 250000
echo "Verified all 250000 increments"
