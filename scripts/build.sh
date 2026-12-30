#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
case "$(blood --version)" in 'blood 0.0.25 '*) ;; *) echo 'Use Blood 0.0.25' >&2;exit 1 ;; esac
mkdir -p out
blood check
blood lint
blood test
BLOOD_CPU=generic blood build --release --opt 3 --lto full -o out/bloodkv
cp out/bloodkv out/bloodkv-cli
(cd out && sha256sum bloodkv bloodkv-cli > SHA256SUMS)
