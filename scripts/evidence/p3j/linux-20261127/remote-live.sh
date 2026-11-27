#!/bin/bash
set -u
R="$HOME/efs-p3j-live-20261127-bc6c8c0bc"
A="$HOME/efs-artifacts/p3j-live-20261127-bc6c8c0bc"
trap 'rc=$?; printf "%s\n" "$rc" > "$A/live-session.exit"' EXIT
exec >"$A/live-session.log" 2>&1
cd "$R/source" || exit 2
export TMPDIR="$R/tmp"
date -Is; uptime
ps -eo user,pid,etime,args >"$A/live-preflight-processes.txt"
ss -ltn >"$A/live-preflight-ports.txt"
for test in test_put_ticket_batch.py test_put_ticket_rpc.py; do
 timeout 90 python3 "tests/$test" >"$A/$test.log" 2>&1
 echo $? >"$A/$test.exit"
done
mkdir -p "$R/runs" "$A/mounted"
python3 scripts/evidence/k170-linux/mounted.py --tree "$R/source" --root "$R/runs" --out "$A/mounted" --tag baseline --port 19360 --writers 2 --blocks 1 >"$A/mounted-baseline.log" 2>&1
rc=$?; echo "$rc" >"$A/mounted-baseline.exit"; [ "$rc" -eq 0 ] || exit 3
python3 scripts/evidence/k170-linux/mounted.py --tree "$R/private" --root "$R/runs" --out "$A/mounted" --tag instrumented --port 19370 --writers 2 --blocks 1 >"$A/mounted-private.log" 2>&1
rc=$?; echo "$rc" >"$A/mounted-private.exit"
for f in "$A"/capture/leader.*.jsonl; do
 [ -f "$f" ] || continue
 python3 scripts/evidence/p3j/private/reduce.py "$f" --manifest "$R/private/p3j-source.json" >"$f.summary.json" 2>"$f.reduce.stderr"
 echo $? >"$f.reduce.exit"
done
ps -eo user,pid,etime,args >"$A/live-postflight-processes.txt"
ss -ltn >"$A/live-postflight-ports.txt"
findmnt -rn >"$A/live-postflight-mounts.txt"
date -Is; uptime
exit "$rc"
