#!/bin/bash
# gate_hooks.sh: green on the right binaries, red both ways, red on nothing to check; the commit id in release and trial.
H=$(dirname "$0")/gate_hooks.sh; T=$(mktemp -d) || exit 1; trap 'rm -f $T/*/*; rmdir $T/* $T' EXIT
mkdir $T/f $T/p $T/b
export C=111111111111; unset GATE_RELEASE
printf 'x test-create-retry y' > $T/f/efs-fuse; printf 'x EFS_FAULT_CRASH y' > $T/f/efsd
printf 'plain' > $T/p/efs-fuse; printf 'plain' > $T/p/efsd
for f in $T/f/* $T/p/*; do printf ' %s' $C >> $f; done
printf 'plain d6c2a095ec2a' > $T/b/efsd; chmod +x $T/*/*
bad=0; t() { local want=$1; shift; bash $H "$@" > /dev/null; local rc=$?; [ $rc = $want ] || { echo "FAIL want rc $want got $rc: $*"; bad=1; }; }
t 0 faults $T/f/efs-fuse $T/f/efsd; t 0 plain $T/p/efs-fuse $T/p/efsd
t 1 faults $T/p/efs-fuse; t 1 faults $T/p/efsd; t 1 plain $T/f/efs-fuse; t 1 plain $T/f/efsd
t 1 faults; t 1 fault $T/f/efsd; t 1 faults $T/f/missing/efsd
t 0 plain $T/b/efsd                                          # a trial allows another commit's binary
GATE_RELEASE=r t 1 plain $T/b/efsd                           # a release run does not
GATE_RELEASE=r t 0 plain $T/p/efsd
GATE_RELEASE=r C=d6c2a095ec2a t 0 plain $T/b/efsd            # the 1.0 tree expects its own id
C= t 1 plain $T/p/efsd; C= GATE_RELEASE=r t 1 plain $T/p/efsd
(unset C; bash $H plain $T/p/efsd > /dev/null) && { echo "FAIL an unset C passed"; bad=1; }
[ $bad = 0 ] && echo "test_gate_hooks PASS"; exit $bad
