#!/bin/bash
# The one tmpfs batch (K255 owed items). On the host, tree root, TMPDIR must not be set by the caller:
#   bash scripts/evidence/create-stall/step5.sh [TMPFS_DIR]   (default /dev/shm/efs-createstall-tmp; XFS dry run: any dir)
# Part 1: default packer pause, quota 1G, 4 mounts x 8 threads, probe every 100 ms, up to MAXRUNS clusters or until 3 stalls.
# Part 2: EFS_FAULT_PACK_FAIL_BACKOFF_MS=40000, same shape, then new files until three close() succeed.
# Summaries go to $HOME/efs-createstall-summary5.txt; the private directory is removed by name at the end.
set -u
T=${1:-/dev/shm/efs-createstall-tmp}
export TMPDIR=$T EFS_EVIDENCE_PORTS=${EFS_EVIDENCE_PORTS:-40100-40199}
cd "$(dirname "$0")/../../.."
OUT=$HOME/efs-createstall-summary5.txt
S1=${S1:-40}; S2=${S2:-75}; REC=${REC:-60}; MAXRUNS=${MAXRUNS:-4}; LIMIT=${LIMIT:-560}
mkdir -p "$T"; : > "$OUT"
t0=$(date +%s); stalls=0
say() { echo "== $* (t=$(( $(date +%s) - t0 )) s)" >> "$OUT"; }
{ say "start"; df -m "$T" | tail -1; grep -E 'MemTotal|MemAvailable' /proc/meminfo; } >> "$OUT"
for n in $(seq 1 "$MAXRUNS"); do
  [ "$stalls" -ge 3 ] && break
  [ $(( $(date +%s) - t0 + S1 + 40 )) -gt "$LIMIT" ] && break
  say "part 1 run $n"
  python3 scripts/evidence/create-stall/create_saturation.py --seconds "$S1" --quota 1G --probe --verify 4x8:1 > "$T/p1-$n.jsonl" 2> "$T/p1-$n.err"
  echo "rc=$?" >> "$OUT"
  python3 scripts/evidence/create-stall/summarize5.py "$T/p1-$n.jsonl" >> "$OUT" 2>&1
  python3 scripts/evidence/create-stall/summarize5.py "$T/p1-$n.jsonl" --stalled && stalls=$((stalls + 1))
  tail -3 "$T/p1-$n.err" >> "$OUT"
done
say "part 1 done, stalls=$stalls"
if [ $(( $(date +%s) - t0 + S2 + REC + 40 )) -le "$LIMIT" ]; then
  say "part 2"
  python3 scripts/evidence/create-stall/create_saturation.py --seconds "$S2" --quota 1G --probe --verify --recover "$REC" \
    --env EFS_FAULT_PACK_FAIL_BACKOFF_MS=40000 4x8:1 > "$T/p2.jsonl" 2> "$T/p2.err"
  echo "rc=$?" >> "$OUT"
  python3 scripts/evidence/create-stall/summarize5.py "$T/p2.jsonl" >> "$OUT" 2>&1
  tail -3 "$T/p2.err" >> "$OUT"
else
  say "part 2 NOT RUN (time)"
fi
{ say "end"; df -m "$T" | tail -1; } >> "$OUT"
# the private directory, with the run files in it, is removed by name below
~/bin/edelete --force --delete "$T" >> "$OUT" 2>&1
echo "removed rc=$?" >> "$OUT"
echo done >> "$OUT"
