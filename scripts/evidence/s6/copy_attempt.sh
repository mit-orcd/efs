#!/bin/bash
# copy_attempt.sh RUN DEST: copy one candidate_run.py attempt off its host and verify the copy (dry_run_host.sh calls it).
# Stores and payloads stay: logs, tables and result files up to 50 MB, logs/ at any size, and the decoder check's output whole
# but for its build tree. Then DEST/SHA256SUMS and, when the decoder check ran to its end, DEST/decoder/SHA256SUMS must verify.
set -eu -o pipefail
mkdir "$2"
dest=$(cd "$2" && pwd)
cd "$1"
{ find . -path ./decoder -prune -o -type f \( -path './logs/*' -o \( -size -50M \( -name '*.log' -o -name '*.json' -o -name '*.tsv' -o -name '*.md' -o -name '*.txt' -o -name '*.out' -o -name SHA256SUMS -o -name complete -o -name commit \) \) \) -print0
  [ ! -d decoder ] || find decoder -path decoder/build -prune -o -type f -print0; } | tar --null -T - -cf - | tar -C "$dest" -xf -
cd "$dest"
sha256sum --quiet -c SHA256SUMS
[ ! -f decoder/SHA256SUMS ] || { cd decoder && sha256sum --quiet -c SHA256SUMS; }
