#!/bin/sh
# k152_mutants.sh BUILT_TREE OLD_TEST OUT: two product mutants of host_pub_unit_abort, each run 3 times under
# the tree's K152 test ("new") and under OLD_TEST ("old", the test file of the base commit). Mutant trees are
# copies beside BUILT_TREE and are removed. "noretire": the abort never hands its RETIRE to the finisher.
# "onegroup": the abort RESOLVEs only the participants of the coordinator's group and still retires.
tree=$1 old=$2 out=$3
mkdir -p "$out" || exit 2
for m in noretire onegroup; do
    t=$(dirname "$tree")/mut-$m
    cp -a "$tree" "$t" || exit 2
    cp "$old" "$t/tests/test_k152_old.py"
    python3 -I - "$t/src/server/raft_host.c" "$m" <<'EOF' || exit 2
import sys
path, mutant = sys.argv[1:]
s = open(path).read()
a = s.index('static void host_pub_unit_abort(')
b = s.index('static int host_pub_unit_commit(', a)
f = s[a:b]
if mutant == 'noretire':
    old, new = '    host_fin_add(h, t, parts, coord, rc == EFS_OK);\n', ''
else:
    old = '        pack_resolve(cmd, t, parts->shard[i], EFS_TXN_ABORT);\n'
    new = ('        if (efs_raft_shard_group(parts->shard[i]) != efs_raft_shard_group(coord))\n'
           '            continue;\n' + old)
assert f.count(old) == 1, old
open(path, 'w').write(s[:a] + f.replace(old, new) + s[b:])
EOF
    (cd "$t" && make -j16 tests/faults/efsd >"$out/$m-build.log" 2>&1) || exit 2
    for v in new old; do
        f=tests/test_k152_double_stale.py
        [ "$v" = old ] && f=tests/test_k152_old.py
        for n in 1 2 3; do
            if pgrep -x efsd >/dev/null || pgrep -x efs-fuse >/dev/null || ss -ltn | grep -q ':187[0-9][0-9] '; then
                echo "STOP: host not free" | tee -a "$out/results.txt"
                exit 3
            fi
            log=$out/$m-$v-$n.log
            (cd "$t" && TMPDIR=$(dirname "$tree")/tmp python3 scripts/evidence/pk/in_range.py 18700 "$f" >"$log" 2>&1)
            rc=$?
            echo "$m $v run $n rc=$rc :: $(grep -E 'AssertionError|PASS' "$log" | head -1 | cut -c1-260)" |
                tee -a "$out/results.txt"
            work=$(sed -n 's/^kept //p' "$log" | tail -1)
            case $work in */efs-k152-*) rm -rf "$work" ;; esac
        done
    done
    rm -rf "$t"
done
