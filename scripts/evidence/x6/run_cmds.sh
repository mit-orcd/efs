#!/bin/bash
# run_cmds.sh SRC FAULTS OUT NAME TRANSPORT CMDFILE : run an own-run command file (the batch D .cmds format,
# scripts/evidence/task-ey/controller/h/*.cmds) on THIS host, any host. Lines are "label<TAB>reps<TAB>command".
# $S = SRC (candidate tree), $F = FAULTS (EFS_FAULTS=1 tree: make EFS_FAULTS=1 efsd efs-fuse efs-mgmt), $T = a fresh
# per-repetition TMPDIR, $KEEP = OUT.keep/NAME/label-i for files a command keeps (outside OUT: nothing there is scanned
# for verdicts). PLAN_ONLY=1 writes OUT/NAME/planned.tsv and runs nothing. TRANSPORT tcp|rdma; rdma needs RDMA_DEV (HCA, e.g. mlx5_0) and RDMA_IP (that HCA's IPv4,
# used by the pump and k05 commands) in the environment. Output: OUT/NAME/{results.tsv,label-i.log}. Exit 1 if any rep fails.
set -u
S=$1; F=$2; out=$3/$4; tr=$5; cmds=$6
[ -d "$S" ] && [ -f "$cmds" ] || { echo "usage: $0 SRC FAULTS OUT NAME tcp|rdma CMDFILE" >&2; exit 2; }
[ "$tr" = rdma ] && { : "${RDMA_DEV:?rdma needs RDMA_DEV}" "${RDMA_IP:?rdma needs RDMA_IP}"; }
# The OR RDMA command set may use one exclusive 100-port block. The fixed-port
# commands run serially; E2 uses base+99 for discovery. Dynamic fixtures use
# the same block through k33_daemons, with no fallback outside it.
if [ -n "${EFS_OWN_PORT_BASE+x}${EFS_TEST_PORT_RANGE+x}" ]; then
  [ "$tr" = rdma ] && [ -n "${EFS_OWN_PORT_BASE:-}" ] || {
    echo "restricted ports require RDMA with EFS_OWN_PORT_BASE; TCP mapping is not supported" >&2
    exit 2
  }
  case $EFS_OWN_PORT_BASE in *[!0-9]*|'') echo "invalid EFS_OWN_PORT_BASE" >&2; exit 2;; esac
  base=$((10#$EFS_OWN_PORT_BASE))
  [ "$base" -ge 1024 ] && [ "$base" -le 65436 ] &&
    { [ "$base" -gt 17999 ] || [ "$((base+99))" -lt 17000 ]; } || {
      echo "unsafe EFS_OWN_PORT_BASE" >&2; exit 2;
    }
  export EFS_TEST_PORT_RANGE="$base-$((base+99))"
fi
mkdir -p "$out"; fail=0
# the repetitions owed, on disk before the first one runs: the driver reads what a cut batch did not run from it
{ printf 'label\treps\n'; awk -F'\t' '$1!="" && $1!~/^#/ {print $1 "\t" $2}' "$cmds"; } > "$out/planned.tsv"
[ -z "${PLAN_ONLY:-}" ] || exit 0
printf 'label\ti\trc\tseconds\n' > "$out/results.tsv"
while IFS=$'\t' read -r label reps cmd; do
  case $label in ''|\#*) continue;; esac
  # the batch D files name that campaign's HCA and address: map them to this host's
  cmd=${cmd//mlx5_2/${RDMA_DEV:-mlx5_2}}; cmd=${cmd//172.16.223.66/${RDMA_IP:-172.16.223.66}}
  if [ -n "${EFS_OWN_PORT_BASE:-}" ]; then
    # These are the explicit bases in the own-run command files, not payloads.
    for old in 19500 19520 19560 19580 19600; do
      cmd=${cmd//$old/@EFS_OWN_PORT_$old@}
    done
    for old in 19500 19520 19560 19580 19600; do
      offset=$((old-19500)); [ "$old" = 19600 ] && offset=0
      cmd=${cmd//@EFS_OWN_PORT_$old@/$((base+offset))}
    done
  fi
  for i in $(seq 1 "$reps"); do
    T=$(mktemp -d "${TMPDIR:-/tmp}/efs-x6-$label-XXXXXX"); s0=$(date +%s)
    ( export S F T TMPDIR=$T EFS_TRANSPORT=$tr KEEP="$3.keep/$4/$label-$i" MEMBER_PROOF=1; [ "$tr" = rdma ] && export EFS_RDMA_DEV=$RDMA_DEV
      cd "$S" && bash -c "$cmd" ) > "$out/$label-$i.log" 2>&1; rc=$?
    # every member's and mount's transport lines go into the log before T is deleted: the proof the driver judges an rdma
    # batch repetition by (a log without such a line is named too)
    while IFS= read -r f; do
      said=$(grep -a -h -o -E '(efsd|efs-fuse): transport .*' "$f" | sort -u)
      if [ -n "$said" ]; then printf '%s\n' "$said" | sed "s|^|MEMBER-TRANSPORT ${f##*/} |"; else echo "MEMBER-TRANSPORT-NONE ${f##*/}"; fi
    done < <(find "$T" -type f -name '*.log' | grep -E '/(efsd[^/]*|efs-fuse[^/]*|n[0-9]+|([^/]*-)?mnt(-[^/]*)?|([^/]*-)?fuse([A-Z]|-[^/]*)?)\.log$' | sort) >> "$out/$label-$i.log"
    # unmount stragglers inside T, then delete the tree (edelete when present, else rm)
    for m in $(awk -v t="$T" 'index($2,t)==1{print $2}' /proc/mounts); do fusermount3 -uz "$m"; done
    if command -v edelete >/dev/null; then edelete --force --delete "$T" >/dev/null; else rm -rf "$T"; fi
    printf '%s\t%s\t%s\t%s\n' "$label" "$i" "$rc" "$(( $(date +%s) - s0 ))" >> "$out/results.tsv"
    [ "$rc" -eq 0 ] || fail=1
  done
done < "$cmds"
exit $fail
