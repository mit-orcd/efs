#!/bin/bash
# Part 7 of the 1.0.1 gate: the cells of the 1.0.1 rows. Every command, floor and host is in part7-rows.tsv; a line
# passes by p7_judge.py on its own output, never by its exit code.
#   p7.sh LETTER COMMIT [HOST] [--small]  LETTER a..d runs the lines of p7a..p7d; e is K508 on the VM efs4 (p7e.sh);
#   f is k465-pairs, a part of its own: it needs RDMA and /data1 (node9900, node9901 or fstor007, alone), p7b an fcstor host.
#   P7_LINES="k398 k484" p7.sh ...    only those lines (a trial). The others are NOTRUN and the part does not pass.
. "$(dirname "$0")/common.sh"
L=${1:?usage: p7.sh a|b|c|d|e|f COMMIT}; shift
case $L in a) H=fcstor005; A=performance; M=40;; b) H=fcstor006; A=performance; M=30;; c) H=fcstor004; A=cluster; M=20;; d) H=fcstor006; A=cluster; M=20;;
    f) H=node9900; A=performance; M=60;;
    e) exec bash "$(dirname "$0")/p7e.sh" "$@";;   # K508, on the VM efs4
    *) gate_fail "unknown part letter $L";; esac
# HOST: the second argument, as in p1.sh; the default is the host the part was measured on
case "${2:-}" in ""|--small) ;; *) H=$2; set -- "$1" "${@:3}";; esac
body() {
    local tbl=$T/scripts/evidence/gate101/part7-rows.tsv src=$HOME/orcd/scratch/efs/efs-src.git bad=0 skip=0
    local row status where cmd line part tree mins rest dir ld rc why j full blog checked=" "
    mk() {  # mk DIR COMMIT MAKE-ARGS...: a tree of its own, built unless there are no arguments
        local d=$1 c=$2; shift 2
        blog=$d.build.log
        mkdir -p $d && git -C $src archive $c | tar -x -C $d || return 1
        [ $# -eq 0 ] || (cd $d && make -j16 "$@" > $d.build.log 2>&1) || return 1
        git -C $src -c core.quotepath=false ls-tree -r $c -- Makefile include src deps tests scripts | gate_tree_check $d || return 1
        case ${d##*/} in   # a copy tree is built by its own command: no line
            plain) gate_build_check $d $C plain;; fault) gate_build_check $d $C faults;;
            base) gate_build_check $d d6c2a095ec2a base;;
        esac
    }
    mkdir -p $MROOT
    full=$(git -C $src rev-parse "$C^{commit}") || return 1
    if [ @BASE@ != none ]; then   # the 1.0 tree as it arrived is the released one
        local tree; tree=$(git -C $src rev-parse '@BASE@^{tree}')
        echo "BASE @BASE@ tree $tree, v1.0.0-alpha tree @TAGTREE@"
        [ "$tree" = @TAGTREE@ ] || { echo "BASE tree differs from v1.0.0-alpha: the part stops"; return 1; }
    fi
    while IFS=$'\t' read -r row status where cmd line part tree mins rest; do
        [ "$part" = "$PART" ] || continue
        if [ -n "@LINES@" ] && [[ " @LINES@ " != *" $line "* ]]; then echo "LINE $line NOTRUN: not asked in this run"; skip=1; continue; fi
        case $tree in
            plain|base) dir=$D/plain; [ -x $dir/efsd ] || mk $dir $full all efsd efs-fuse efs-mgmt tests/faults/efsd;;
            fault) dir=$D/fault; [ -x $dir/efsd ] || mk $dir $full fault-gate-bins;;
            copy)  dir=$D/copy-$line; mk $dir $full;;
        esac && { [ $tree != base ] || [ -x $D/base/tests/faults/efsd ] || mk $D/base @BASE@ all tests/faults/efsd EFS_GIT_ID=d6c2a095ec2a EFS_GIT_DESCRIBE=d6c2a095ec2a; } \
            || { echo "LINE $line failed: build (see $blog)"; bad=1; continue; }
        # what a line of this tree starts, checked once per tree; a mismatch stops the part
        case "$checked" in *" $tree "*) ;; *)
            case $tree in
                plain|base) gate_hooks plain $dir/efs-fuse $dir/efsd && gate_hooks faults $dir/tests/faults/efsd || return 1
                    [ $tree != base ] || { C=d6c2a095ec2a gate_hooks plain $D/base/efs-fuse $D/base/efsd \
                        && C=d6c2a095ec2a gate_hooks faults $D/base/tests/faults/efsd; } || return 1;;
                fault) gate_hooks faults $dir/efs-fuse $dir/efsd $dir/tests/faults/efsd || return 1;;
            esac
            [ $tree = copy ] || checked="$checked$tree ";;
        esac
        [ $tree != copy ] || echo "HOOKS not checked for $line: its command builds its own tree"
        ld=$STORE/$line; mkdir -p $ld/t
        cmd=${cmd//\{SRC\}/$dir}; cmd=${cmd//\{BASE\}/$D\/base}; cmd=${cmd//\{D\}/$ld}
        cmd=${cmd//\{C\}/$full}; cmd=${cmd//\{RUNID\}/$RUNID}; cmd=${cmd//\{BASESHA\}/@BASE@}
        [ "$SMALL" = 1 ] && cmd=${cmd//seq [0-9])/seq 1)}
        echo "== $line ($row) $(date +%H:%M) on $(hostname -s): $cmd"
        ( cd $dir && EFS_STORE_ROOT=$ld TMPDIR=$ld/t EFS_MOUNT_ROOT=$MROOT timeout -k 30 $((mins * 60)) bash -c "$cmd" ) < /dev/null > $D/$line.out 2>&1
        rc=$?
        why=$(python3 $T/scripts/evidence/gate101/p7_judge.py $tbl $line $D/$line.out); j=$?
        echo "LINE $line $why (cell rc $rc, not read for the verdict; output $D/$line.out)"
        # the one allowed red (k510_judge.py): K387C only in the shape of K510 or K538; never counted as a pass
        if [ $j,$line = 1,k387 ] && [ "$SMALL" != 1 ] && python3 $D/k510_judge.py --cell $D/$line.out $ld > $D/judge.out 2>&1; then
            j=allowed; sed -n "s/^ALLOWED /allowed: /p" $D/judge.out >> $D/allowed.txt
        fi
        [ $line != k387 ] || [ ! -s $D/judge.out ] || cat $D/judge.out
        case $j,$line in
            0,*|allowed,*) ;;
            3,k501-mounted) [ $rc -lt 124 ] || bad=1   # a cell killed at its time limit is a hang, not "not reached"
                echo "COUNT K501 mounted: state not reached (not a pass; the row passes by its units)";;
            3,*) skip=1;;
            *) bad=1;;
        esac
    done < <(tail -n +2 $tbl)
    [ $bad = 0 ] || return 1
    [ $skip = 0 ] || { echo "lines NOTRUN: see the LINE lines in log.txt" > $D/notrun.txt; return 3; }
}
# the body runs on the host: the line selection goes with it as text
case ${P7_LINES:-} in *[!a-z0-9\ -]*) gate_fail "P7_LINES: line names only";; esac
# The base lines (p7a) build 1.0 on the host. The shared repository is shallow and refuses d6c2a095ec2a with its history
# ("missing necessary objects"), so its tree is sent as a commit without parents; the same one every time (fixed dates).
base=none tagtree=none
if [ $L = a ] || [ $L = f ]; then   # f: pair_load.sh takes 1.0 by the same sha
    tagtree=$(git -C "$GATE_ROOT" rev-parse --verify 'v1.0.0-alpha^{tree}') || gate_fail "no tag v1.0.0-alpha; nothing was started"
    base=$(GIT_AUTHOR_DATE='@0 +0000' GIT_COMMITTER_DATE='@0 +0000' git -C "$GATE_ROOT" -c user.name=gate101 -c user.email=gate101@localhost \
        commit-tree 'd6c2a095ec2a^{tree}' -m 'gate101: the 1.0 tree (d6c2a095ec2a) without history') \
        && bash "$GATE_SEND" $base >/dev/null || gate_fail "send-src of the 1.0 tree failed; nothing was started"
fi
GATE_EXTRA=(k510_judge.py p3_judge.py)
eval "$(declare -f body | sed "s/@LINES@/${P7_LINES:-}/g; s/@BASE@/$base/g; s/@TAGTREE@/$tagtree/g")"
gate_main p7$L $H $A $M "1.0.1 gate part 7$L: cells of the 1.0.1 rows" body "$@"
