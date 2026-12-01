#!/bin/bash
# gate-sampled.sh WORK TREE: one whole gate (`make test-all`, 8 jobs) of TREE as
# the coordinator runs it, inside private user, network, mount and process
# namespaces (nothing binds a host port; every leftover process dies with the
# namespace), sampled from outside every 2 s: disk, dirty pages, and which of
# this user's processes wrote how much. WORK/gate/ gets the samples, the start
# and end of each wrapped unit command and a copy of summary.txt and timings.tsv.
# Differences from a gate host: tests run as namespace root, and /tmp/efs and
# /tmp/efs-mount are hidden behind empty directories.
W=$(cd "$1" && pwd) || exit 2; T=$(cd "$2" && pwd) || exit 2
G=$W/gate; mkdir -p "$G" "$W/hidden" "$W/gtmp"
export EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:-$HOME/efs-deps/libfuse}
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
FL="$(PKG_CONFIG_PATH=$libdir/pkgconfig pkg-config --libs fuse3) -Wl,-rpath,$libdir"
( cd "$T" && PKG_CONFIG_PATH=$libdir/pkgconfig LD_LIBRARY_PATH=$libdir make -j24 FUSE_LIBS="$FL" test-bins > "$G/prebuild.log" 2>&1 ) || exit 2
for b in test_query_delta test_kv_lsm test_kv_lsm_concurrent; do
    [ -e "$T/tests/$b.real" ] && continue
    mv "$T/tests/$b" "$T/tests/$b.real"
    printf '#!/bin/bash\nTIMEFORMAT="%%R %%U %%S"; s=$(date +%%s.%%N)\n{ time "$0.real" "$@" 2>&3; } 3>&2 2>"%s/t.$$"; rc=$?\necho "$s rc=$rc real-user-sys $(cat "%s/t.$$") %s ${EFS_QUERY_DELTA_DIRS:+DIRS} $*" >> "%s/windows.txt"; rm -f "%s/t.$$"; exit $rc\n' \
        "$G" "$G" "$b" "$G" "$G" > "$T/tests/$b"
    chmod +x "$T/tests/$b"
done
/usr/bin/python3 - "$G" <<'P' & sampler=$!
import os, subprocess, sys, time
G = sys.argv[1]
io = subprocess.Popen(['iostat', '-y', '-x', '-d', '-t', '2', 'md0', 'sda', 'sdb'], stdout=open(G + '/iostat.txt', 'w'),
                      env=dict(os.environ, S_TIME_FORMAT='ISO'))
mem = open(G + '/mem.tsv', 'w'); wr = open(G + '/writers.tsv', 'w'); last = {}
try:
    while True:
        now = time.time()
        m = dict(l.split(':') for l in open('/proc/meminfo'))
        mem.write('%.1f\t%s\t%s\t%s\n' % (now, m['Dirty'].split()[0], m['Writeback'].split()[0], open('/proc/loadavg').read().split()[0])); mem.flush()
        for p in os.listdir('/proc'):
            if not p.isdigit():
                continue
            try:
                if os.stat('/proc/' + p).st_uid != os.getuid():
                    continue
                f = dict(l.split(': ') for l in open('/proc/%s/io' % p).read().splitlines())
                n = int(f['write_bytes']) - int(f['cancelled_write_bytes']) * 0
                d = n - last.get(p, 0); last[p] = n
                if d >= 1 << 20:
                    a = open('/proc/%s/cmdline' % p, 'rb').read().replace(b'\0', b' ').decode('utf-8', 'replace')
                    c = os.readlink('/proc/%s/cwd' % p)
                    e = open('/proc/%s/environ' % p, 'rb').read().split(b'\0')
                    t = next((x.decode()[7:] for x in e if x.startswith(b'TMPDIR=')), '')
                    wr.write('%.1f\t%s\t%d\t%s\t%s\t%s\n' % (now, p, d, t.split('/')[-1], a[:140], c[-60:]))
            except (OSError, KeyError, ValueError):
                pass
        wr.flush()
        time.sleep(2)  # measurement tool only: the sampling period
finally:
    io.kill()
P
# the sampler runs beside the gate, outside its namespaces
date +%s.%N > "$G/start"
setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child bash -c '
    for d in /tmp/efs /tmp/efs-mount; do [ -d $d ] && mount --bind "$0/hidden" $d; done
    ip link set lo up || exit 2
    cd "$1" && TMPDIR="$0/gtmp" EFS_TEST_JOBS=8 bash scripts/make_test_summary.sh > "$0/gate/gate.log" 2>&1' "$W" "$T"
echo "gate exit $?" >> "$G/start"
date +%s.%N >> "$G/start"
pkill_io=$(pgrep -P $sampler); kill $sampler $pkill_io 2>/dev/null; wait $sampler 2>/dev/null
cp "$T/summary.txt" "$T/timings.tsv" "$T/progress.txt" "$G/"; cp "$T"/tmp/fail-*.log "$G/" 2>/dev/null
echo done > "$G/done"
