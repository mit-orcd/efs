#!/bin/sh
# The two series of facts item 1, from the root of a built tree; LD_LIBRARY_PATH, TMPDIR set by the caller.
#   run_truncate.sh OUT_DIR
set -u
out=$1
export EFS_EVIDENCE_PORTS=${EFS_EVIDENCE_PORTS:-19400-19499}
run() { log=$1; shift
    timeout -k 30 3600 python3 -u scripts/evidence/k185/gate_ports.py scripts/evidence/facts/truncate_beside.py "$@" \
        < /dev/null > "$out/$log" 2>&1
    echo "$log rc=$?" >> "$out/done"; }
run healthy.log --seconds 60 --cells "$(
    for w in other same; do for r in 5 20 50; do for s in multi single; do printf '%s:%s:%s:above,' $s $w $r; done; done; done
    printf 'multi:other:50:above:10,single:other:50:above:10,multi:other:20:zero,single:other:20:zero,'
    printf 'multi:other:20:burst,single:other:20:burst,'
    printf 'multi:other:0:above:1:8,single:other:0:above:1:8,multi:other:0:above:1:8:ac,single:other:0:above:1:8:ac')"
run slowdisk.log --seconds 60 --fsync-delay-us 5000 --dbg --cells \
    multi:other:5:above,multi:other:20:above,multi:same:20:above,single:other:20:above,multi:other:0:above:1:8:ac,single:other:0:above:1:8:ac,multi:other:0:burst:1:8:ac,single:other:0:burst:1:8:ac
echo all-done >> "$out/done"
