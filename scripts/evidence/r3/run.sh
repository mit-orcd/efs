#!/bin/bash
# usage: run.sh NAME TREE SCRIPT [VAR=value...]  one run in a screen, at most 280 s, with the pre-run check beside it
n=$1 tree=$2 script=$3; shift 3
A=$HOME/efs-artifacts/r3-20261127
export SCREENDIR=$HOME/efs-r3/.screen; mkdir -m 700 -p $SCREENDIR
{ date -u +%FT%TZ; cat /proc/loadavg; echo "-- efsd"; pgrep -a efsd; echo "-- listen"; ss -ltn; echo "-- fuse mounts"; grep ' fuse' /proc/mounts; echo "-- screens"; screen -ls; } > $A/$n.pre 2>&1
if ss -ltn | grep -qE '127\.0\.0\.1:189[0-9]{2} '; then echo "ports 18900-18999 in use, not run"; exit 2; fi
cat > $HOME/efs-r3/one.sh <<EOT
cd $tree && env TMPDIR=$HOME/efs-r3/tmp $* timeout -s INT -k 10 270 python3 $HOME/efs-r3/ports.py $script > $A/$n.out 2>&1; echo rc=\$? >> $A/$n.out; touch $HOME/efs-r3/$n.done
EOT
rm -f $HOME/efs-r3/$n.done; screen -dmS efs-r3 bash $HOME/efs-r3/one.sh || exit 2
for i in $(seq 285); do [ -e $HOME/efs-r3/$n.done ] && break; [ $i = 12 ] && ss -ltnp 2>/dev/null | grep -E 'efsd|efs-fuse|symlink-replay' > $A/$n.ports; sleep 1; done
echo "-- after: efsd $(pgrep -c -x efsd) mounts $(grep -c efs-r3 /proc/mounts)"; tail -3 $A/$n.out | cut -c1-200
