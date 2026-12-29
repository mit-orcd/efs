R=${R:-/data1/07/k401t2}; export R
B=/data1/07/k401r # the trees, built there by the stopped RDMA series
say() { echo "$*" >> $R/out; }; stop() { say "STOP: $*"; say DONE; exit 1; }
export PYTHONDONTWRITEBYTECODE=1 EFS_STORE_ROOT=$R/store TMPDIR=/tmp/efs/mounts/k401r PATH=$R/bin:$PATH
F=$HOME/efs/libfuse/3.18.3; export EFS_FUSE_PREFIX=$F LIBFUSE_PREFIX=$F LD_LIBRARY_PATH=$F/lib:$F/lib64
python3 - $B/head/scripts/evidence/k401/cells.c $R/cells.c <<'PY'
import sys
s = open(sys.argv[1]).read()
for a, b in (('if (strcmp(mode, "seq") && strcmp(mode, "shuffle"))', 'if (strcmp(mode, "seq") && strcmp(mode, "shuffle") && strcmp(mode, "rand"))'),
             ('? 8 * CHUNK : CHUNK;', '? 8 * CHUNK : block;'), ('((span - len) / CHUNK) * CHUNK;', '((span - len) / len) * len;')):
    assert s.count(a) == 1, a
    s = s.replace(a, b)
open(sys.argv[2], 'w').write(s)
PY
cc -O2 -Wall -Wextra -Werror -pthread $R/cells.c -o $R/cells || stop cells
say "start $(hostname) $(date +%T) load $(cut -d' ' -f1-3 /proc/loadavg)"
timeout 3600 /usr/bin/python3 $R/rate.py "$@" > $R/rate.out 2>&1 < /dev/null
say "rate rc=$? load $(cut -d' ' -f1-3 /proc/loadavg) mounts left $(grep -c k401r /proc/mounts)"
say DONE
