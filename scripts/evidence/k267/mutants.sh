#!/bin/bash
# K267: each mutant of the product change must fail tests/test_store_gc. usage: mutants.sh TREE  (a built scratch copy; TMPDIR on a real disk)
set -u
cd "$1" || exit 2
cp src/server/store.c store.c.k267
mut() { # name old new
    cp store.c.k267 src/server/store.c
    python3 - "$2" "$3" <<'PY' || { echo "$1: NOT APPLIED"; return; }
import sys
p = 'src/server/store.c'; t = open(p).read(); assert t.count(sys.argv[1]) == 1; open(p, 'w').write(t.replace(sys.argv[1], sys.argv[2]))
PY
    make tests/test_store_gc >"mutant-$1.log" 2>&1 || { echo "$1: BUILD FAILED"; return; }
    if ./tests/test_store_gc >"mutant-$1.log" 2>&1; then echo "$1: SURVIVED"; else echo "$1: killed: $(grep -m1 Assertion "mutant-$1.log" | sed 's/.*test_store_gc.c:\([0-9]*\).*Assertion .\(.*\). failed./line \1 \2/')"; fi
}
mut start-at-root-0 'fragment_index) % n;' 'fragment_index) % 1;'
mut no-fall-through 'if (rc == EFS_OK) {
            if (loc' 'if (rc != EFS_ERR_NOT_FOUND) {
            if (rc != EFS_OK) return rc;
            if (loc'
mut precedence-reversed 'if (rc == EFS_ERR_FRAG_FORMAT || rc == EFS_ERR_FRAG_IDENTITY ||
            rc == EFS_ERR_CHECKSUM ||
            (failed == EFS_ERR_NOT_FOUND && rc != EFS_ERR_NOT_FOUND))' 'if (rc != EFS_ERR_NOT_FOUND &&
            (failed == EFS_ERR_NOT_FOUND || rc == EFS_ERR_IO))'
mut integrity-lost 'rc == EFS_ERR_FRAG_FORMAT || rc == EFS_ERR_FRAG_IDENTITY ||
            rc == EFS_ERR_CHECKSUM ||
            (failed' '(failed'
mut always-bounce 'if (len == alloc && !((uintptr_t)out & 4095u))' 'if (0)'
cp store.c.k267 src/server/store.c
make tests/test_store_gc >/dev/null 2>&1
rm -f store.c.k267 mutant-*.log
