# runs on the Mac: bash fsync-many.sh COMMIT RUN, from this directory (fcstor006, 008, 009, 011 and node9900 checked out; calls.py in
# ~/orcd/scratch/efs/fsync-split/ on ORCD)
set -euo pipefail
O=/Users/mike/git/efs/.claude/coord-scripts/orcd; C=$1; R=$2; S=172.16.223.62
W='$HOME/orcd/scratch/efs/fsync-split'; SC="$W/$R/fsync-many-host.sh"
$O fcstor006 "mkdir -p $W/$R && cat > $SC" < fsync-many-host.sh
$O fcstor006 "cat > $W/$R/many.py" < many.py
screen_wait() { # host name command
    $O $1 "screen -dmS $2 bash -c 'bash $SC $3 > $W/$R/$2.out 2>&1; echo EXIT \$? >> $W/$R/$2.out'"
    while ! $O $1 "grep -q '^EXIT' $W/$R/$2.out 2>/dev/null"; do sleep 15; done
    $O $1 "cat $W/$R/$2.out"; $O $1 "grep -qx 'EXIT 0' $W/$R/$2.out"; }
for V in diag; do screen_wait fcstor006 $R-build-$V "build $C $R $V"; done
for V in diag; do
    for p in "fcstor008 172.16.223.62" "fcstor009 172.16.223.63" "fcstor011 172.16.223.65"; do set -- $p
        $O $1 "bash $SC member $C $R $V $2 $S"; done
    $O node9900 "screen -dmS $R-big bash -c 'bash $SC big $C $R $V $S > $W/$R/$R-big.out 2>&1; echo EXIT \$? >> $W/$R/$R-big.out'"
    rc=0; screen_wait fcstor006 $R-client-$V "client $C $R $V $S" || rc=$?
    for _ in $(seq 24); do $O node9900 "grep -q '^EXIT' $W/$R/$R-big.out" && break; sleep 10; done
    $O node9900 "cat $W/$R/$R-big.out"
    for h in fcstor011 fcstor009 fcstor008; do $O $h "bash $SC stop $C $R $V"; done
    [ $rc = 0 ]
done
echo ALL-DONE
