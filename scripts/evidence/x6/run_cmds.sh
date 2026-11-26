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
mkdir -p "$out"; fail=0
# the repetitions owed, on disk before the first one runs: the driver reads what a cut batch did not run from it
{ printf 'label\treps\n'; awk -F'\t' '$1!="" && $1!~/^#/ {print $1 "\t" $2}' "$cmds"; } > "$out/planned.tsv"
[ -z "${PLAN_ONLY:-}" ] || exit 0
printf 'label\ti\trc\tseconds\n' > "$out/results.tsv"
while IFS=$'\t' read -r label reps cmd; do
  case $label in ''|\#*) continue;; esac
  # the batch D files name that campaign's HCA and address: map them to this host's
  cmd=${cmd//mlx5_2/${RDMA_DEV:-mlx5_2}}; cmd=${cmd//172.16.223.66/${RDMA_IP:-172.16.223.66}}
  for i in $(seq 1 "$reps"); do
    T=$(mktemp -d "${TMPDIR:-/tmp}/efs-x6-$label-XXXXXX"); s0=$(date +%s)
    ( export S F T TMPDIR=$T EFS_TRANSPORT=$tr KEEP="$3.keep/$4/$label-$i" MEMBER_PROOF=1; [ "$tr" = rdma ] && export EFS_RDMA_DEV=$RDMA_DEV
      cd "$S" && bash -c "$cmd" ) > "$out/$label-$i.log" 2>&1; rc=$?
    # the members' own transport lines go into the log before T is deleted (the proof for the rdma batches)
    mt=$(find "$T" \( -name 'n[0-9]*.log' -o -name 'efsd-n[0-9]*.log' \) -exec grep -h -E 'efsd: transport ' {} + 2>/dev/null | sed -E 's/^.*(efsd: transport )/\1/' | sort | uniq -c | sed 's/^ */MEMBER-TRANSPORT /')
    [ -n "$mt" ] && printf '%s\n' "$mt" >> "$out/$label-$i.log"
    # a repetition that started members but shows none on rdma proves nothing about rdma: the driver reads this line as NOTRUN
    if [ "$tr" = rdma ] && [ -n "$(find "$T" \( -name 'n[0-9]*.log' -o -name 'efsd-n[0-9]*.log' \) | head -1)" ] && ! printf '%s\n' "$mt" | grep -q 'transport rdma: rdma on'; then
      echo "NOTRUN: $label rep $i started members and none shows rdma" >> "$out/$label-$i.log"
    fi
    # unmount stragglers inside T, then delete the tree (edelete when present, else rm)
    for m in $(awk -v t="$T" 'index($2,t)==1{print $2}' /proc/mounts); do fusermount3 -uz "$m"; done
    if command -v edelete >/dev/null; then edelete --force --delete "$T" >/dev/null; else rm -rf "$T"; fi
    printf '%s\t%s\t%s\t%s\n' "$label" "$i" "$rc" "$(( $(date +%s) - s0 ))" >> "$out/results.tsv"
    [ "$rc" -eq 0 ] || fail=1
  done
done < "$cmds"
exit $fail
