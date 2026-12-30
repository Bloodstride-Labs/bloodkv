#!/bin/bash
# Requires a disposable Linux VM with mount namespaces and root.
set -euo pipefail
test "$(id -u)" = 0
cd "$(dirname "$0")/.."
work=$(mktemp -d /tmp/bkv-full-XXXXXXXX)
trap 'rmdir "$work"' EXIT
unshare --mount --propagation private bash -euc '
    mount -t tmpfs -o size=2m,nosuid,nodev,mode=0700 tmpfs "$1"
    cd "$1"
    install -m 755 "$2" ./bloodkv
    install -m 644 "$3" ./storage.py
    chown nobody:nogroup .
    exec runuser -u nobody -- /usr/bin/python3 storage.py ./bloodkv
' _ "$work" "$PWD/out/bloodkv" "$PWD/tests/storage.py"
