#!/usr/bin/env bash
# Build a pinned reference environment, then run the bench offline.
set -euo pipefail
cd "$(dirname "$0")"
root=$(cd ../.. && pwd -P)
compiler=$(rustc --print sysroot)
[[ $(rustc --version) == "rustc 1.100.1 "* ]]
out=${OUT:-"$PWD/build/archive"}
mkdir -p "$out"
out=$(cd "$out" && pwd -P)
[[ -z $(ls -A "$out") ]] || { echo "Need empty OUT directory" >&2; exit 2; }
context=$(mktemp -d)
trap 'rm -rf "$context"' EXIT
cp Archive.Dockerfile "$context/Dockerfile"
cp /etc/ssl/certs/ca-certificates.crt "$context/"
docker build --iidfile "$context/image-id" "$context"
case "$(uname -m)" in
    aarch64|arm64) target=bench ;;
    x86_64) target=bench-x86-focal ;;
    *) echo "This study supports Linux ARM64 and x86-64." >&2; exit 2 ;;
esac
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
    --user "$(id -u):$(id -g)" --tmpfs /tmp:rw,nosuid,nodev,size=512m \
    --mount "type=bind,source=$compiler,target=/opt/rust,readonly" \
    --mount "type=bind,source=$root,target=/src,readonly" \
    --mount "type=bind,source=$out,target=/out" \
    "$(cat "$context/image-id")" make "$target" OUT=/out JOBS="${JOBS:-2}"
