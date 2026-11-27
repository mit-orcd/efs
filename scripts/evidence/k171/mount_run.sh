#!/bin/bash
# One K171 mount test, 300 s at most. usage: mount_run.sh <name> <tree under ~/efs-k171> <command...>
# Leftovers are the processes running a binary built under ~/efs-k171 and the
# mounts below it; they are stopped by exact pid. Text logs of the fixture are
# kept; its stores are deleted with edelete when the test passed.
root=$HOME/efs-k171; L=$root/logs/mount; export TMPDIR=$root/tmp; mkdir -p "$L" "$TMPDIR"
n=$1; tree=$2; shift 2; cd "$root/$tree" || exit 2
leftovers() { for p in /proc/[0-9]*; do e=$(readlink "$p/exe" 2>/dev/null); case $e in "$root"/*) echo "${p#/proc/}";; esac; done; }
mounts() { awk -v r="$root/" 'index($2, r)==1 {print $2}' /proc/mounts; }
[ -z "$(leftovers)$(mounts)" ] || { echo "$n: not started, leftovers before it"; exit 2; }
ls -1 "$TMPDIR" >"$L/$n.before"
s=$(date +%s)
timeout --kill-after=5 300 "$@" >"$L/$n.out" 2>&1; rc=$?
echo "$n rc=$rc seconds=$(( $(date +%s) - s ))" | tee -a "$L/summary.txt"
for pid in $(leftovers); do
    echo "$n leftover pid=$pid $(tr '\0' ' ' </proc/$pid/cmdline 2>/dev/null)" | tee -a "$L/summary.txt"
    kill -TERM "$pid" 2>/dev/null; timeout 10 tail --pid="$pid" -f /dev/null || { kill -KILL "$pid"; echo "$n pid=$pid needed SIGKILL" | tee -a "$L/summary.txt"; }
done
for m in $(mounts); do echo "$n leftover mount $m" | tee -a "$L/summary.txt"; fusermount3 -u "$m" || fusermount3 -uz "$m"; done
logs=0; broken=0
for w in $(ls -1 "$TMPDIR" | grep -vxFf "$L/$n.before"); do
    mkdir -p "$L/$n-work/$w"
    while IFS= read -r f; do
        rel=${f#"$TMPDIR/$w/"}; mkdir -p "$L/$n-work/$w/$(dirname "$rel")"; cp "$f" "$L/$n-work/$w/$rel"; logs=$((logs+1))
    done < <(find "$TMPDIR/$w" -type f \( -name '*.log' -o -name '*.out' -o -name '*.json' -o -name '*.jsonl' \) -size -20M)
    [ $rc -eq 0 ] && ~/bin/edelete --force --delete "$TMPDIR/$w" >/dev/null
done
broken=$(grep -rah 'progress-contract broken' "$L/$n-work" "$L/$n.out" 2>/dev/null | wc -l)
mlogs=$(grep -rl 'efs-fuse\|CLOSE-PROF\|flush-meta\|session' "$L/$n-work" 2>/dev/null | wc -l)
echo "$n logs_kept=$logs client_or_session_logs=$mlogs progress-contract_broken_lines=$broken" | tee -a "$L/summary.txt"
tail -3 "$L/$n.out" | cut -c1-300
