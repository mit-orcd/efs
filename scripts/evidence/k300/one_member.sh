#!/bin/bash
# K300: seven mounts, both metadata leaders forced onto ONE member, TCP, builds alternating, N runs each.
# Run in screen on the host. Trees must hold tests/faults/efsd, efs-fuse, efs-mgmt (make EFS_FUSE_PREFIX=... tests/faults/efsd).
#   one_member.sh N LOGDIR LABEL=TREE [LABEL=TREE ...]
# Each run: scripts/evidence/k300/placed_seven_clients.py (the k21 seven-clients test, posix_suite --suite all, 8 jobs per
# mount, per-test limits 75 s dir_many_files and 30 s others). Run r puts both leaders on member (r-1)%3+1.
# Summary line per run in LOGDIR/summary.txt; kept member logs of red runs are not evidence to commit.
# SPLIT=1 puts group 2's leader on the next member instead (split leaders).
# KEEP_ALL=1 also keeps the (gzipped) logs and result tables of passing runs. STORE_BASE / MOUNT_BASE default to the intel1 layout.
N=$1; L=$2; shift 2; mkdir -p "$L"; : > "$L/summary.txt"
SB=${STORE_BASE:-/data1/efs/runs}; MB=${MOUNT_BASE:-/data1/efs/mounts}
for ((r = 1; r <= N; r++)); do for pair in "$@"; do
  b=${pair%%=*}; T=${pair#*=}; m=$(( (r - 1) % 3 + 1 )); g=$m; [ -z "$SPLIT" ] || g=$(( m % 3 + 1 ))
  S=$SB/k300-$b-$r; W=$MB/k300-$b-$r; mkdir -p "$S" "$W"
  s=$(date +%s)
  (cd "$T" && K300_PLACE=$m,$g EFS_STORE_ROOT=$S timeout 900 python3 scripts/evidence/k300/placed_seven_clients.py --work "$W" $EXTRA_ARGS > "$L/$b-$r.log" 2>&1); rc=$?
  echo "$b run $r leaders=$m,$g rc=$rc secs=$(( $(date +%s) - s )) load=$(cut -d' ' -f1 /proc/loadavg) $(grep '^VERDICT' "$L/$b-$r.log" | cut -c1-120 | tr '\n' ';')" >> "$L/summary.txt"
  for t in dir_many_files names_crazy_dirs; do echo "  $t: $(grep -hw $t "$W"/results/m*.tsv 2>/dev/null | cut -f1-4 | tr '\t' ' ' | tr '\n' ';' | cut -c1-500)" >> "$L/summary.txt"; done
  if [ $rc -ne 0 ] || [ -n "$KEEP_ALL" ]; then mkdir -p "$L/$b-$r.d"; for f in "$W"/k21/n*.log "$W"/k21/m*.log "$W"/results/m*.tsv; do [ -f "$f" ] && gzip -c "$f" > "$L/$b-$r.d/$(basename "$f").gz"; done; fi
  $HOME/bin/edelete --force --delete "$S" > /dev/null; $HOME/bin/edelete --force --delete "$W" > /dev/null
done; done
echo SERIES-DONE >> "$L/summary.txt"
