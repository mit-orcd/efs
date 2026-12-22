#!/bin/bash
# Run: bash scripts/evidence/a14-create/a14-collect.sh TRANSPORT PLACEMENT SUFFIX (original authorized fixture and staged screen helper). Page: docs/status/2026-12/a14-lock-physical-empty-create-baseline.md.
set -euo pipefail
helper="$HOME/git/efs/.claude/coord-scripts/orcd"
run=a14-lock-sol-roadmap-01a296fd
p=/tmp/efs/logs/65d80c3478ad-sol-roadmap/$run
transport=$1 placement=$2 suffix=$3
name="$transport-collect-$placement-$suffix"
remote() { local cmd; printf -v cmd '%q ' "$@"; "$helper" fstor007 "$cmd"; }
remote bash "$p/v3/a14-screen-job.sh" "$run-$name" "$p/$name" bash -ec '
 p=$1 t=$2 place=$3 name=$4 run=$5
 cd "$p"; test "$(cat "$t-matrix-$place.rc")" = 0
 if [[ $t == tcp && $place == 1 ]]; then
   mountpoint -q "/data1/efs/mounts/$run-tcp"
   test ! -e tcp-placement-2.log
   test ! -e rdma-mount.log
   if screen -ls | grep -F "$run-tcp-matrix-1"; then exit 1; fi
 fi
 set -o noclobber
 tar -czf - -- "$t-matrix-$place."{log,rc} "$t-placement-$place."{log,rc} "$t"-mounted-"$place"-* > "$name.tgz"
 sha256sum "$name.tgz"
' bash "$p" "$transport" "$placement" "$name" "$run"
for _ in {1..20}; do
 if rc=$(remote cat "$p/$name.rc" 2>/dev/null); then
  test "$rc" = 0
  remote cat "$p/$name.log" > "work/$name.log"
  remote cat "$p/$name.tgz" > "work/$name.tgz"
  actual=$(shasum -a 256 "work/$name.tgz" | awk '{print $1}')
  test "$actual" = "$(tail -1 "work/$name.log" | awk '{print $1}')"
  mkdir -p work/a14-evidence
  tar -xkzf "work/$name.tgz" -C work/a14-evidence
  exit
 fi
 sleep 2
done
exit 1
