#!/bin/bash
# san.sh: both sanitizer lists' entries whose test uses a k33_daemons cluster, on DIR/full.gz (as in gate.sh), in a
# private network namespace; the harness logs a member that stop kills at its deadline (DIR/<mode>.kills). Patches
# the extracted tree only. DIR=$SA_W (default /tmp/efs-gate-sasan). Not on a gate host.
W=${SA_W:-/tmp/efs-gate-sasan}; cd $W || exit 2
export EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:-$HOME/efs-deps/libfuse}
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
export PKG_CONFIG_PATH=$libdir/pkgconfig LD_LIBRARY_PATH=$libdir
mkdir -p tree log t && tar -xzf $HOME/efs-base-6ede10a1e.tar.gz -C tree || exit 2
(cd tree && zcat ../full.gz | git apply --binary -p1 > ../apply.log 2>&1) || { echo apply-failed; exit 2; }
python3 - <<'PY'
from pathlib import Path
p = Path('tree/tests/k33_daemons.py'); t = p.read_text()
a = '        except subprocess.TimeoutExpired:\n            p.kill()\n            p.wait()\n\n    def stop_all(self):'
assert t.count(a) == 1
p.write_text(t.replace(a, a.replace('            p.kill()\n', "            with open(os.environ.get('EFS_STOPLOG', os.devnull), 'a') as f:\n"
    "                f.write('killed at the stop deadline: %r SLOW=%s\\n' % (p.args[:2], SLOW))\n            p.kill()\n")))
PY
for k in tsan asan; do
    : > $W/$k.kills
    names=$(cd tree && python3 - $k <<'PY'
import re, sys
from pathlib import Path
lists = re.findall(r"<<'LEOF'\n(.*?)\nLEOF", Path('tests/sanitizer_check.sh').read_text(), re.S)
out = []
for line in lists[0 if sys.argv[1] == 'tsan' else 1].split('\n'):
    m = re.match(r'^(\w+)\|(.*)$', line)
    if m and any(Path(f).is_file() and 'k33_daemons' in Path(f).read_text() for f in re.findall(r'tests/[\w/]+\.py', m.group(2))):
        out.append(m.group(1))
print(' '.join(out))
PY
)
    echo "$k entries: $(echo $names | wc -w): $names"
    (cd tree && EFS_STOPLOG=$W/$k.kills TMPDIR=$W/t EFS_SAN_ONLY="$names" EFS_SAN_LOGDIR=$W/log/$k \
        setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child \
        sh -c "ip link set lo up || exit 2; timeout 3000 bash tests/sanitizer_check.sh $k; exit \$?") > $W/$k.out 2>&1
    echo "$k rc=$? $(grep -E '^(FAIL) |^VERDICT' $W/$k.out | tr '\n' ' ') passed=$(grep -c '^PASS ' $W/$k.out) kills=$(wc -l < $W/$k.kills)"
done
echo "SAN-DONE $(date +%T)"
