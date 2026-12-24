#!/bin/bash
# gate_hooks.sh: green on the right binaries, red both ways, red on nothing to check.
H=$(dirname "$0")/gate_hooks.sh; T=$(mktemp -d) || exit 1; trap 'rm -f $T/*/*; rmdir $T/* $T' EXIT
mkdir $T/f $T/p
printf 'x test-create-retry y' > $T/f/efs-fuse; printf 'x EFS_FAULT_CRASH y' > $T/f/efsd
printf 'plain' > $T/p/efs-fuse; printf 'plain' > $T/p/efsd; chmod +x $T/*/*
bad=0; t() { local want=$1; shift; bash $H "$@" > /dev/null; local rc=$?; [ $rc = $want ] || { echo "FAIL want rc $want got $rc: $*"; bad=1; }; }
t 0 faults $T/f/efs-fuse $T/f/efsd; t 0 plain $T/p/efs-fuse $T/p/efsd
t 1 faults $T/p/efs-fuse; t 1 faults $T/p/efsd; t 1 plain $T/f/efs-fuse; t 1 plain $T/f/efsd
t 1 faults; t 1 fault $T/f/efsd; t 1 faults $T/f/missing/efsd
[ $bad = 0 ] && echo "test_gate_hooks PASS"; exit $bad
