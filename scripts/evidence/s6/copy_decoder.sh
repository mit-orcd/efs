#!/bin/bash
# copy_decoder.sh DECODER DEST: copy the decoder check's output, without its build tree, into the new directory DEST and
# verify it against DECODER's SHA256SUMS. Group DC of candidate_groups.tsv does not pass without it.
set -eu -o pipefail
mkdir -p "$(dirname "$2")"
mkdir "$2"
(cd "$1" && tar --exclude=./build -cf - .) | tar -C "$2" -xf -
cd "$2"
sha256sum --quiet -c SHA256SUMS
