#!/bin/sh
# series.sh OUT RUNDIR ROUNDS NAME=TREE...: ROUNDS times, one run after another, the K125 group command
# (scripts/candidate_groups.tsv, port base changed) on every built tree with its own harness: first as it is ("plain"),
# then through fsync_retry.py ("retry"). Trees alternate, so host drift falls on all of them. OUT/<mode>-<name>-<i>/
# keeps the harness output, report.json, the writers' progress files and the logs; stores are deleted after each run.
# Stops if OUT/stop exists or a run leaves a process behind. PORT= (env) the harness's base port, default 19400.
set -u
mkdir -p "$1" "$2" || exit 2
OUT=$(cd "$1" && pwd) RUN=$(cd "$2" && pwd) N=$3
shift 3
HERE=$(cd "$(dirname "$0")" && pwd)
clean() {
    [ -d "$1" ] || return 0
    if [ -x "$HOME/bin/edelete" ]; then "$HOME/bin/edelete" --force --delete "$1" > /dev/null 2>&1; else rm -rf "$1"; fi
}
i=1
while [ $i -le "$N" ]; do
    for mode in plain retry; do
        for pair in "$@"; do
            [ -e "$OUT/stop" ] && break 3
            name=${pair%%=*} tree=${pair#*=} T=$RUN/k125 K=$OUT/$mode-${pair%%=*}-$i
            clean "$T"; mkdir -p "$T" "$K"
            prog=tests/live/append_failover.py
            [ $mode = plain ] || prog="$HERE/fsync_retry.py $tree"
            s=$(date +%s)
            (cd "$tree" && TMPDIR=$T timeout -k 30 900 python3 -u $prog --root "$T/run" --port "${PORT:-19400}" --rel "$tree" \
                --records 8000 --writers 4 --failover kill --interval 4 --first-event 3 --down 5) > "$K/stdout" 2>&1 < /dev/null
            rc=$?
            cp "$T"/run/report.json "$T"/run/writer-*-progress.json "$T"/run/fsync-calls-*.json "$K"/ 2> /dev/null
            cp -r "$T/run/logs" "$K/logs" 2> /dev/null
            printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$mode" "$name" "$i" "$rc" "$(($(date +%s) - s))" "$s" >> "$OUT/runs.tsv"
            left=$(ps -u "$(id -un)" -o pid=,args= | grep -F "$T/run" | grep -v grep)
            if [ -n "$left" ]; then
                printf 'process left after %s:\n%s\n' "$K" "$left" > "$OUT/stop"
                break 3
            fi
            clean "$T"
        done
    done
    i=$((i + 1))
done
echo done > "$OUT/done"
