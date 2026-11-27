#!/bin/sh
# K175: each mutant of txn.c's reduce read must fail tests/test_reduce_scan_unlocked.
# usage (on a Linux build host): mutants.sh TREE   (a copy of the head; txn.c is restored at the end)
cd "$1" || exit 2
keep=$(mktemp) log=$(mktemp)
cp src/meta/txn.c "$keep"
try() { # name, python replacement
    cp "$keep" src/meta/txn.c
    python3 - "$2" "$3" <<'P' || { echo "$1: pattern missing"; return; }
import sys
p='src/meta/txn.c'; s=open(p).read(); assert s.count(sys.argv[1])==1; open(p,'w').write(s.replace(sys.argv[1],sys.argv[2]))
P
    if timeout 120 make -j8 tests/faults/test_reduce_scan_unlocked > "$log" 2>&1; then
        timeout 30 ./tests/faults/test_reduce_scan_unlocked > "$log" 2>&1; rc=$?
        echo "$1: rc=$rc $(grep -m3 -E 'FAIL|OK|Sanitizer' "$log" | cut -c1-160 | tr '\n' ' ')"
    else echo "$1: build failed"; fi
}
try no-bound 'if (vlen > EFS_TXN_RED_COLLECT_MAX - a->len) {' 'if (0) {'
try stop-at-first-buffer 'uint32_t cap = 2 * a->cap; /* a record is smaller than first[] */' 'uint32_t cap = a->cap; if (a->len) return 0;'
try drop-pending '            pend_add(pend, &t, &p);
        if (dec != EFS_TXN_COMMIT)
            continue;' '            (void)0;
        if (dec != EFS_TXN_COMMIT)
            continue;'
try partial-fold-on-bound '    if (rc == EFS_OK)
        rc = red_fold(&a, coord, ctx, out, pend);' '    if (rc == EFS_OK || rc == EFS_ERR_BUSY)
        { int f = red_fold(&a, coord, ctx, out, pend); if (rc == EFS_OK) rc = f; }'
try ignore-collect-error '        rc = a.rc;
    if (rc == EFS_OK)' '        rc = EFS_OK;
    if (rc == EFS_OK)'
try reclaim-busy 'if (rc == EFS_ERR_STALE && pend) {' 'if (0) {'
try reclaim-skip-record '            pend->overflow = 1; /* the recheck reports moved */
            return EFS_OK;' '            continue;'
try reclaim-no-retry '            pend->overflow = 1; /* the recheck reports moved */
            return EFS_OK;' '            return EFS_OK;'
try reclaim-undecided '        if (rc == EFS_ERR_STALE && pend) {' '        if (rc == EFS_ERR_STALE) { dec = EFS_TXN_UNDECIDED; rc = EFS_OK; }
        if (rc == EFS_ERR_STALE && pend) {'
cp "$keep" src/meta/txn.c && rm -f "$keep" "$log"
make -j8 tests/faults/test_reduce_scan_unlocked > /dev/null 2>&1 && ./tests/faults/test_reduce_scan_unlocked
