#!/bin/bash
set -euo pipefail
test "$#" = 2 || { echo "Usage: bash tests/power/run.sh OUT VMLINUZ" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
out=$(realpath "$1")
kernel=$(realpath "$2")
test -x "$out/bloodkv" && test -x "$out/bloodkv-cli" && test -f "$kernel"
umask 077
work=$(mktemp -d /tmp/bloodkv-power.XXXXXXXX)
trap '[[ $work == /tmp/bloodkv-power.???????? ]] && rm -rf -- "$work"' EXIT
cd "$work"
mkdir -p initfs/{bin,dev,etc,proc,sys,tmp,mnt,secret,lib/x86_64-linux-gnu,lib64}
PYTHONPATH="$here/.." python3 - <<'PY'
from pathlib import Path
import secrets,json
from tls import keys
home=Path("initfs/secret")
keys(home)
(home/"peer").write_text(secrets.token_hex(32))
(home/"peer").chmod(0o600)
(home/"members").write_text(json.dumps({"group":secrets.token_hex(16),"voters":[dict(name="localhost",host=f"192.0.2.{n}",port=6380) for n in range(1,4)]}))
PY
install -m 755 /usr/bin/busybox initfs/bin/
ln -sf busybox initfs/bin/sh
for exe in bloodkv bloodkv-cli;do install -m 755 "$out/$exe" "initfs/bin/$exe";done
cp -L /lib64/ld-linux-x86-64.so.2 initfs/lib64/
cp -L /lib/x86_64-linux-gnu/{libssl.so.3,libz.so.1,libcrypto.so.3,libc.so.6} initfs/lib/x86_64-linux-gnu/
install -m 755 "$here/guest.sh" initfs/init
(cd initfs;find . -print0|cpio --quiet -0 -o -H newc|gzip -1)>initrd.gz
for i in 1 2 3;do
    truncate -s 96M "disk$i"
    mkfs.ext4 -q -F "disk$i"
done
python3 -u "$here/guests.py" "$kernel"
