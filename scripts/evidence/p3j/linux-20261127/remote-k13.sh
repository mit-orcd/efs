#!/bin/bash
set -u
R="$HOME/efs-p3j-live-20261127-bc6c8c0bc"
A="$HOME/efs-artifacts/p3j-live-20261127-bc6c8c0bc"
trap 'rc=$?; printf "%s\n" "$rc" > "$A/k13-session.exit"' EXIT
exec >"$A/k13-session.log" 2>&1
export TMPDIR="$R/tmp"
date -Is; uptime
for variant in source private; do
 work="$R/k13-$variant"
 [ ! -e "$work" ] || exit 2
 python3 - "$R/$variant" "$work" >"$A/k13-$variant.log" 2>&1 <<'PY'
import runpy,signal,sys
from pathlib import Path
source,work=map(Path,sys.argv[1:])
def expired(signum,frame):raise TimeoutError('K13 owner deadline/signal: '+str(signum))
signal.signal(signal.SIGALRM,expired);signal.signal(signal.SIGTERM,expired);signal.alarm(1800)
sys.path.insert(0,str(source/'tests/live'))
sys.argv=[str(source/'tests/live/k13_ticket_cluster.py'),'--source',str(source),'--work',str(work),'--port','19380']
runpy.run_path(sys.argv[0],run_name='__main__')
PY
 rc=$?;echo "$rc" >"$A/k13-$variant.exit"
 ps -eo user,pid,etime,args >"$A/k13-$variant-postflight-processes.txt"
 findmnt -rn >"$A/k13-$variant-postflight-mounts.txt"
 [ "$rc" -eq 0 ] || exit "$rc"
done
for f in "$A"/capture-v2/leader.*.jsonl; do
 [ -f "$f.summary.json" ] && continue
 python3 "$R/source/scripts/evidence/p3j/private/reduce.py" "$f" --manifest "$R/private/p3j-source.json" >"$f.summary.json" 2>"$f.reduce.stderr"
 echo $? >"$f.reduce.exit"
done
date -Is; uptime
