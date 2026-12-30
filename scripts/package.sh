#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
test "$(dpkg --print-architecture)" = amd64
root=$(mktemp -d /tmp/bloodkv-deb.XXXXXXXX)
trap 'rm -rf -- "$root"' EXIT
docs="$root/usr/share/doc/bloodkv"
install -d "$root/DEBIAN" "$root/usr/bin" "$docs"
install -m 755 out/bloodkv "$root/usr/bin/bloodkv"
ln -s bloodkv "$root/usr/bin/bloodkv-cli"
install -m 644 LICENSE "$docs/copyright"
install -m 644 README.md SECURITY.md CLUSTER.md "$docs/"
cat > "$root/DEBIAN/control" <<EOF
Package: bloodkv
Version: 0.11.0
Architecture: amd64
Maintainer: harshitgupta31415 <harshitgupta31415@users.noreply.github.com>
Section: database
Priority: optional
Depends: libc6 (>= 2.36), libssl3t64, zlib1g
Homepage: https://github.com/Bloodstride-Labs/bloodkv
Description: RESP2 server with TLS, journaling and replication in Blood
 An experimental cache for trusted development environments.
 Installation never starts a network listener.
EOF
package=bloodkv_0.11.0_amd64.deb
dpkg-deb --root-owner-group --build "$root" "out/$package"
dpkg-deb -x "out/$package" "$root/check"
cmp out/bloodkv "$root/check/usr/bin/bloodkv-cli"
(cd out && sha256sum bloodkv bloodkv-cli "$package" > SHA256SUMS && sha256sum -c SHA256SUMS)
