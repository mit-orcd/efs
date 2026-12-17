#!/bin/bash
# K342: the seven-mount driver with fsync() EIO forced in one case of every suite: read back after all suites, trees gone.
# Usage: driver_readback.sh TREE RUNDIR WORKBASE full|cut   (cut: SIGTERM to the driver once a second EIO is listed)
T=$1; R=$2; W=$3/$4; mkdir -p "$R/store" "$R/tmp" "$R/hook" "$W"
cat > "$R/hook/sitecustomize.py" <<'PY'
import errno, os, sys
a = getattr(sys, 'orig_argv', [])
if '--worker' in a and a[a.index('--worker') + 1] == 'truncate_big_ftruncate_honest':
    real = os.fsync
    def fsync(fd):
        n = fd if isinstance(fd, int) else fd.fileno()
        if os.readlink('/proc/self/fd/%d' % n).endswith('/big'):
            raise OSError(errno.EIO, 'injected')
        return real(fd)
    os.fsync = fsync
PY
cd "$T" || exit 1
export EFS_STORE_ROOT=$R/store TMPDIR=$R/tmp PYTHONPATH=$R/hook EFS_READ_PROF=1
timeout --foreground 1800 python3 scripts/evidence/k21/seven_clients.py --work "$W" --quota 4G --jobs 2 > "$R/$4.log" 2>&1 &
d=$!
if [ "$4" = cut ]; then
  while kill -0 $d 2>/dev/null && [ "$(cat "$W"/results/*.owed 2>/dev/null | wc -l)" -lt 2 ]; do sleep 1; done
  kill -TERM $d
fi
wait $d; echo "driver rc=$?"
grep -E "^suite=|^kept trees|^VERDICT" "$R/$4.log" | cut -c1-220
echo "raft-status blocks: $(grep -c '^raft-status member=' "$R/$4.log") admit_busy fields: $(grep -o 'admit_busy=[0-9]*' "$R/$4.log" | tr '\n' ' ' | cut -c1-200)"
echo "cut suites: $(grep -h 'suite cut by signal' "$W"/results/*.tsv 2>/dev/null | wc -l) rows"
echo "read-prof lines: $(cat "$W"/k21/n*.log | grep -c -i 'read-prof\|read_prof\|ri_parent') timeouts: $(cat "$W"/k21/n*.log | grep -c admitted-read-timeout)"
