#!/usr/bin/env bash
set -eu
evidence=$1
for case in mtime_monotonic_many_writes dir_many_files; do
    path=$evidence/focused/profile-$case
    for i in $(seq 1 260); do
        [ ! -s "$path/identity.json" ] || break
        sleep 1
    done
    if [ ! -s "$path/identity.json" ]; then
        echo "$case: profile identity unavailable"
        continue
    fi
    pids=$(python3 - "$path/identity.json" <<'PY'
import json, os, pathlib, sys
processes = json.load(open(sys.argv[1]))['processes']
for proc in processes:
    base = pathlib.Path('/proc') / str(proc['pid'])
    stat = (base / 'stat').read_text().rsplit(')', 1)[1].split()
    if int(stat[19]) != proc['start_ticks'] or os.readlink(base / 'exe') != proc['exe']:
        raise SystemExit('wrong process identity')
print(','.join(str(proc['pid']) for proc in processes))
PY
    ) || continue
    duration=15
    if [ "$case" = dir_many_files ]; then duration=75; fi
    printf '%s pids=%s duration=%s\n' "$(date --iso-8601=ns)" "$pids" "$duration"
    sudo -n /usr/bin/perf record -e cpu-clock -F 49 --call-graph fp -p "$pids" \
        -o "$path/cpu.perf" -- /usr/bin/sleep "$duration" > "$path/cpu-record.log" 2>&1 &
    recorder=$!
    sudo -n /usr/bin/perf stat -e task-clock,context-switches,syscalls:sys_enter_fsync,syscalls:sys_enter_fdatasync \
        -p "$pids" -- /usr/bin/sleep "$duration" > "$path/sync-count.log" 2>&1 &
    stats=$!
    wait "$recorder" || echo "$case: perf record failed"
    wait "$stats" || echo "$case: perf stat failed"
    sudo -n /usr/bin/perf report --stdio --no-children --sort comm,dso,symbol -i "$path/cpu.perf" > "$path/cpu-report.txt" 2>&1 || true
done
