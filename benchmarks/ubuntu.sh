#!/bin/bash
# A reproducible second-host check. Nothing is installed to a system prefix.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
base=09cabfa86eb79ab7ca6204cbed8aae9695852112
mode=${2:-local}
if [[ $mode == single ]];then
    base=9759f52c415d453b83b1e776b99d8669e417e449
elif [[ $mode == tcp ]];then
    base=a7036e2d5f7dc937d96b584ec02b2a90b2417347
elif [[ $mode != local ]];then
    echo "Choose local, tcp or single" >&2
    exit 2
fi
results=$(realpath -m "$1")
mkdir -p "$results"
tmp=$(mktemp -d /tmp/bkv-compare.XXXXXXXX)
trap '[[ $tmp == /tmp/bkv-compare.???????? ]] && rm -rf -- "$tmp"' EXIT
cd "$tmp"
mkdir current previous redis valkey
git -C "$root" archive "$base" | tar -xf - -C previous
git -C "$root" archive HEAD | tar -xf - -C current
fetch() {
    curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 "$1" -o "$2"
    printf '%s  %s\n' "$3" "$2" |sha256sum -c -
}
fetch 'https://packages.redis.io/deb/pool/noble/r/re/redis-server_8.12.2-1rl1~noble1_amd64.deb' redis.deb \
    d8dbe60f70ce81db18ca3a1a2bc2c3bece5ee049ea7842ec310e91f9d971b255
fetch 'https://download.valkey.io/releases/valkey-9.2.2-noble-x86_64.tar.gz' valkey.tgz \
    b9269f448de34920e3c3feba967d85cafc242af2d40ebb6f91c5cb697969f48a
dpkg-deb -x redis.deb redis
tar -xzf valkey.tgz -C valkey
for tree in previous current; do
    (cd "$tree"; sh scripts/build.sh)
done
if [[ $mode == tcp || $mode == single ]]; then
    args=(--engine "$tmp/current/out/bloodkv" --previous "$tmp/previous/out/bloodkv"
        --redis "$tmp/redis/usr/bin/redis-server" --valkey "$tmp/valkey/valkey-9.2.2-noble-x86_64/bin/valkey-server"
        )
    if [[ $mode == single ]];then
        args+=(--rounds 80 --serial 512 --depths 1)
    else
        args+=(--rounds 12 --serial 1024 --batches 96 --depths 1 64 256 512)
    fi
    for driver in wire client; do
        extra=()
        if [[ $driver == wire ]];then extra=(--wire);fi
        sudo unshare -n /usr/bin/python3 -B -u current/benchmarks/network_reads.py "${args[@]}" "${extra[@]}" --out "$results/$mode-$driver.json"
    done
    exit
fi
args=(--pin --transport-control --engine "$tmp/current/out/bloodkv" --previous "$tmp/previous/out/bloodkv"
      --redis "$tmp/redis/usr/bin/redis-server" --valkey "$tmp/valkey/valkey-9.2.2-noble-x86_64/bin/valkey-server")
# Create an isolated loopback network. All servers run as the invoking user.
run_test(){
    sudo unshare -n /bin/bash -ec 'ip link set lo up; exec runuser -u "$1" -- /usr/bin/python3 "$2" "${@:3}"' \
        _ "$(id -un)" "$tmp/current/benchmarks/reads.py" "${args[@]}" "$@"
}
run_test --interleave --rounds 100 --count 1024 --out "$results/interleaved.json"
run_test --rounds 10 --count 4096 --out "$results/fresh.json"
/usr/bin/python3 current/benchmarks/read_summary.py "$results/interleaved.json" "$results/fresh.json"
