#!/bin/bash
# gate_hooks.sh: green on the right binaries, red both ways, red on nothing to check; the commit id in release and trial.
H=$(dirname "$0")/gate_hooks.sh; T=$(mktemp -d) || exit 1; trap 'rm -f $T/*/*; rmdir $T/* $T' EXIT
export C=111111111111; unset GATE_RELEASE
mk() { printf '#!/bin/sh\necho "%s %s (x)"\n# %s\n' "${1##*/}" "$2" "$3" > $1; }   # path, reported id, other bytes
mkdir $T/f $T/p $T/b
mk $T/f/efs-fuse $C test-create-retry; mk $T/f/efsd $C EFS_FAULT_CRASH
mk $T/p/efs-fuse $C plain; mk $T/p/efsd $C plain
mk $T/b/efsd d6c2a095ec2a $C      # the 1.0 binary holds the part's id too (its build path does); only --version tells
chmod +x $T/*/*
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
# the tree check: the commit's files pass; an edited or a missing one stops it
mkdir -p $T/t/src; echo one > $T/t/src/a; echo two > "$T/t/src/b c"
list=$(cd $T/t && for f in src/a "src/b c"; do printf '100644 blob %s\t%s\n' $(git hash-object "$f") "$f"; done)
tr_() { echo "$list" | bash $H tree $T/t > /dev/null; local rc=$?; [ $rc = $1 ] || { echo "FAIL tree: want rc $1 got $rc ($2)"; bad=1; }; }
tr_ 0 clean; echo edited > $T/t/src/a; tr_ 1 edited; rm -f $T/t/src/a; tr_ 1 missing
bash $H tree $T/t < /dev/null > /dev/null && { echo "FAIL an empty file list passed"; bad=1; }
rm -f "$T/t/src/b c"; rmdir $T/t/src $T/t
# compare-builds.sh: the 1.0 base lines are not held against the tested commit; any other difference stops it
CB=$(dirname "$0")/compare-builds.sh; R=$(mktemp) || exit 1
cb() { printf '#!/bin/sh\ncat <<E\n%b\nE\n' "$2" > $R; chmod +x $R; GATE_ORCD=$R bash $CB 111111111111 p7a h > /dev/null; local rc=$?; [ $rc = $1 ] || { echo "FAIL compare-builds: want rc $1 got $rc ($3)"; bad=1; }; }
P='BUILD p7a h efsd aa id=111111111111 tree=plain'; B='BUILD p7a h efsd bb id=d6c2a095ec2a tree=base'
cb 0 "$P\n$B" "plain and base"; cb 1 "$B" "base only"; cb 1 "$P\nBUILD p7a h efsd cc id=222222222222 tree=faults" "another id"
cb 1 "$P\nBUILD-MISMATCH p7a efsd does not carry d6c2a095ec2a tree=base" "base mismatch"
rm -f $R
# common.sh: the run script a part sends to its host holds every function the part script defines, or the host answers
# "command not found" (6e, arm_run)
G=$(cd "$(dirname "$0")" && pwd); W=$(mktemp -d) || exit 1; mkdir $W/api
echo '[{"name": "h", "store_root": "/tmp/s/<run>", "mount_root": "/tmp/m/<run>"}]' > $W/api/host; echo 'exit 0' > $W/ok
printf '#!/bin/sh\necho 1111111111111111111111111111111111111111\n' > $W/git; chmod +x $W/git   # the hosts' trees have no .git
# chk SCRIPT ARG...: its run script is written, parses, and holds every function the script defines
chk() {
    local p=$1 f; shift
    PATH=$W:$PATH GATE_COORD=$W GATE_RELEASE= GATE_HOST=h GATE_TRACKER=file://$W GATE_SEND=$W/ok GATE_CHECKOUT=$W/ok GATE_DRY=$W/run CLAUDE_CODE_HOST_SESSION_ID=x \
        bash $p "$@" > $W/out 2>&1 && bash -n $W/run || { echo "FAIL no run script from $p $*: $(tail -2 $W/out)"; bad=1; return; }
    for f in $(sed -n 's/^\([a-z_0-9]*\)() .*/\1/p' $p); do grep -q "^$f ()" $W/run || { echo "FAIL $p: $f is not in the run script"; bad=1; }; done
    rm -f $W/run
}
for p in $(grep -l '^gate_main p' $G/p*.sh | grep -v -e '/p7.sh$' -e '/pcells.sh$'); do chk $p HEAD; done
for g in k14c5 ot; do chk $G/pcells.sh $g HEAD; done
PATH=$W:$PATH GATE_COORD=$W GATE_RELEASE=r GATE_HOST=h GATE_TRACKER=file://$W GATE_SEND=$W/ok GATE_CHECKOUT=$W/ok GATE_DRY=$W/run CLAUDE_CODE_HOST_SESSION_ID=x \
    bash $G/p6e.sh HEAD > $W/out 2>&1; grep -q 'books its hosts at the tracker only' $W/out && [ ! -e $W/run ] || { echo "FAIL a release run took another tracker"; bad=1; }
rm -f $W/api/host $W/ok $W/git $W/out; rmdir $W/api $W
[ $bad = 0 ] && echo "test_gate_hooks PASS"; exit $bad
