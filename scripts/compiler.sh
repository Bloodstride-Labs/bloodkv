#!/bin/sh
# Run from the project root. Extract the pinned compiler without installing it.
set -eu
dest=${1:-"$PWD/build/toolchain"}
mkdir -p "$dest"
file="$dest/blood-0.0.25.tar.gz"
curl --proto '=https' --proto-redir '=https' -fLsS --retry 3 \
  https://github.com/anomalyco/blood/releases/download/v0.0.25/blood-0.0.25-linux-x86_64.tar.gz -o "$file"
printf '%s  %s\n' 0c5e90877eda2a174500dbe02f37b35b0c5e771a7e60919b3eb42cb517fd7e84 "$file" | sha256sum -c -
tar -xzf "$file" -C "$dest"
"$dest/blood" --version
