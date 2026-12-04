#!/bin/sh
# Prepare the two Tenacious source packages for an isolated compatibility build.
set -eu
if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
    echo "usage: $0 EMPTY_OUTPUT_DIRECTORY [CACHED_ORIGINAL_SOURCES]" >&2
    exit 2
fi
recipes=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ "$#" -eq 2 ]; then
    cache=$(CDPATH= cd -- "$2" && pwd)
fi
mkdir -p "$1"
cd "$1"
if [ -n "$(ls -A)" ]; then
    echo "output directory must be empty" >&2
    exit 1
fi

if [ "$#" -eq 2 ]; then
    while read -r checksum input; do
        cp "$cache/$input" .
    done < "$recipes/SHA256SUMS"
else
    apt-get source --download-only rust-rmcp=3.10.0-1 rust-rmcp-macros=3.10.0-1
fi
sha256sum -c "$recipes/SHA256SUMS"

for source in rust-rmcp-macros rust-rmcp; do
    tree=$source-3.10.0
    dpkg-source -x "${source}_3.10.0-1.dsc" "$tree"
    if [ "$source" = rust-rmcp-macros ]; then
        description='Compile the macros with Tenacious release syn 2 and darling 0.23.'
        patch --batch --fuzz=0 -d "$tree" -p1 < "$recipes/macro-control.patch"
        patches="$tree/debian/patches"
        mkdir -p "$patches"
        for change in tenacious-syn2-darling023.patch tenacious-receiver.patch; do
            cp "$recipes/$change" "$patches/"
            printf '%s\n' "$change" >> "$patches/series"
        done
    else
        description='Rebuild the archive source with the local Tenacious macro package.'
    fi

    changelog="$tree/debian/changelog"
    {
        printf '%s (3.10.0-1~linkwiseubuntu1) UNRELEASED; urgency=medium\n\n' "$source"
        printf '  * %s\n\n' "$description"
        printf ' -- Linkwise development <linkwise.dev@gmail.com>  Fri, 04 Dec 2026 15:30:00 +0000\n\n'
        cat "$changelog"
    } > "$changelog.new"
    mv "$changelog.new" "$changelog"
done
