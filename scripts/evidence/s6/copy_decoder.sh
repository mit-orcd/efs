#!/bin/bash
# copy_decoder.sh DECODER DEST: copy the decoder check's output, without its build tree, into the new directory DEST and
# verify the copy against its SHA256SUMS. Exit 0 copied and verified; 1 not copied (no SHA256SUMS included); 4 the copy
# does not verify. Group DC of candidate_groups.tsv runs it after its check, under its own limit, and passes only on 0.
set -u -o pipefail
mkdir -p "$(dirname "$2")" && mkdir "$2" && [ -f "$1/SHA256SUMS" ] || exit 1
(cd "$1" && tar --exclude=./build -cf - .) | tar -C "$2" -xf - || exit 1
cd "$2" && sha256sum --quiet -c SHA256SUMS || exit 4
