# runs on the Mac: bash fsync-sep.sh COMMIT RUN, from this directory (the four hosts already checked out; calls.py in
# ~/orcd/scratch/efs/fsync-split/ on ORCD)
set -euo pipefail
O=/Users/mike/git/efs/.claude/coord-scripts/orcd; C=$1; R=$2; S=172.16.223.62
W='$HOME/orcd/scratch/efs/fsync-split'; SC="$W/$R/fsync-sep-host.sh"
$O fcstor006 "mkdir -p $W/$R && cat > $SC" < fsync-sep-host.sh
screen_wait() { # host name command
    $O $1 "screen -dmS $2 bash -c 'bash $SC $3 > $W/$R/$2.out 2>&1; echo EXIT \$? >> $W/$R/$2.out'"
    while ! $O $1 "grep -q '^EXIT' $W/$R/$2.out 2>/dev/null"; do sleep 15; done
    $O $1 "cat $W/$R/$2.out"; $O $1 "grep -qx 'EXIT 0' $W/$R/$2.out"; }
for V in plain diag; do screen_wait fcstor006 $R-build-$V "build $C $R $V"; done
for V in plain diag; do
    for p in "fcstor008 172.16.223.62" "fcstor009 172.16.223.63" "fcstor011 172.16.223.65"; do set -- $p
        $O $1 "bash $SC member $C $R $V $2 $S"; done
    rc=0; screen_wait fcstor006 $R-client-$V "client $C $R $V $S" || rc=$?
    for h in fcstor011 fcstor009 fcstor008; do $O $h "bash $SC stop $C $R $V"; done
    [ $rc = 0 ]
done
echo ALL-DONE
