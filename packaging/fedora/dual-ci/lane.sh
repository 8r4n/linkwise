#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C
arch=$1
group=$2
test "$(uname -m)" = "$arch"
case "$arch:$RUNNER_ARCH" in
    x86_64:X64) image=amd64 ;;
    aarch64:ARM64) image=arm64 ;;
    *) exit 2 ;;
esac
kit=$RUNNER_TEMP/kit
results=$RUNNER_TEMP/results
upstream=$results
metadata=$results/host-$group
mkdir -p "$metadata"
lscpu | head -n14 | tee "$metadata/cpu.txt"
sha256sum --quiet -c inputs.sha256
python3 fetch.py "$kit" "$arch" | tee "$metadata/prepare.log"
docker build --pull --build-arg "BUILDER_UID=$(id -u)" -t native - <Dockerfile 2>&1 | tee "$metadata/docker.log"
test "$(docker image inspect -f '{{.Architecture}}' native)" = "$image"
docker run --rm --network none -v "$PWD:/ci:ro" -v "$kit:/kit" native \
    createrepo_c --quiet -g "/ci/$arch-comps.xml" "/kit/repo/$arch"

one() {
    local name=$1 out=$results/$1 deps=$RUNNER_TEMP/deps-$1
    shift
    echo "::group::Offline Mock $name on $arch"
    mkdir "$out" "$deps"
    for dep in "$@"; do
        local run=$upstream/rust-$dep/run
        (cd "$run/rpms" && sha256sum --quiet -c ../outputs.sha256)
        cp "$run"/rpms/*.noarch.rpm "$deps/"
    done
    if [[ $name == linkwise-modem ]]; then
        find "$deps" -name '*.rpm' -printf '%f\n' | sort | diff -u qa/expected.txt -
    fi
    (cd "$deps"; find . -type f -name '*.rpm' -print0 | sort -z | xargs -r0 sha256sum) >"$out/inputs.sha256"
    docker run --rm --network none --cap-add SYS_ADMIN --security-opt apparmor=unconfined \
        -v "$PWD:/ci:ro" -v "$kit:/kit:ro" -v "$deps:/deps:ro" -v "$out:/work" \
        native bash /ci/build.sh "$arch" "$name" 2>&1 | tee "$out/runner.log"
    echo "::endgroup::"
    cat "$out/run/tests.txt" | tee -a "$GITHUB_STEP_SUMMARY"
}
case "$group" in
    audio)
        one rust-dasp_sample
        one rust-cpal dasp_sample
        one rust-hound
        one rust-claxon ;;
    mail)
        one rust-hashify
        one rust-mail-parser hashify
        one rust-mail-builder hashify mail-parser ;;
    mcp)
        one rust-rmcp-macros
        one rust-rmcp rmcp-macros ;;
    linkwise)
        upstream=$RUNNER_TEMP/incoming
        one linkwise-modem dasp_sample cpal hound claxon hashify mail-parser mail-builder rmcp-macros rmcp ;;
    *) exit 2 ;;
esac
