#!/usr/bin/env python3
"""The 1.0.1 gate's readers check themselves on the lines the parts write, so that a changed line is caught by make test."""
import tarfile
import base64, os, re, subprocess, sys, tempfile
from pathlib import Path

gate = Path(__file__).resolve().parents[1] / 'scripts/evidence/gate101'
# D117: a part that can mount sends the mounts of a numbered-slot host to /tmp/efs/mounts (without it they land under
# /data1/NN). Every p*.sh carries the line or is named here with the reason and the text that shows it.
MOUNT_LINE = re.compile(r'EFS_MOUNT_ROOT=(/tmp/efs/mounts/|\$MROOT\b)')
EXEMPT = {  # part: (file that shows it, text there, why no line)
    'p1b.sh': ('p1b.sh', '--mount-dir "$mountfresh"', 'run_fault_gate.py mounts under --mount-dir, from the mount root'),
    'p7e.sh': ('p7e.sh', 'd=/data1/efs/runs/$run', 'runs on the VM efs4 only, which has no numbered slot'),
    'p8.sh': ('../compat101/gate.sh', 'CELL_MNT=/tmp/efs/mounts/$run', 'its cells mount under CELL_MNT'),
    'p8b.sh': ('p8b.sh', 'k102-take-over/cell.py', 'its cell has no mount'),
    'p8c.sh': ('../k549/files-job.sh', 'EFS_MOUNT_ROOT=/data1/efs/mounts/$(basename $R)', 'the job sets its own mount root'),
    'p9.sh': ('../k475/takeover.sh', 'MNT=$(mounts_of "$CLIENT"', 'mounts under the tracker\'s mount_root'),
}
LATER = ()  # parts that lack the line until a named commit adds it
where = Path(sys.argv[1]) if len(sys.argv) > 1 else gate  # an argument checks another copy of the parts
parts = sorted(p.name for p in where.glob('p[0-9]*.sh'))
bad = [f'{n}: no EFS_MOUNT_ROOT line' for n in parts if n not in EXEMPT and n not in LATER and not MOUNT_LINE.search((where / n).read_text())]
bad += [f'{n}: has the line now; take it off LATER' for n in LATER if MOUNT_LINE.search((where / n).read_text())]
bad += [f'{n}: exempt ({why}), but {f} no longer shows it' for n, (f, text, why) in EXEMPT.items() if text not in (gate / f).read_text()]
if bad or len(parts) < 20:
    sys.exit('mount root (%d parts):\n' % len(parts) + '\n'.join(bad))

checks = [[sys.executable, str(gate / script), '--self-check']
          for script in ('collect_results.py', 'p7_judge.py', 'p7_ab.py', 'k508_blocks.py',
                         '../k518/window_reach.py')]
checks += [['bash', str(gate / 'test_gate_hooks.sh')], ['bash', str(gate / 'test_gate_rdma.sh')], [sys.executable, str(gate / 'test_p3_judge.py')]]
checks += [[sys.executable, str(gate / 'test_p1_judge.py')], ['bash', str(gate / 'test_pair_load_checks.sh')]]
for check in checks:
    # their output only on failure: a passing command's text with a verdict word in it is counted as not run
    r = subprocess.run(check, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        sys.exit('%s: rc %d\n%s' % (' '.join(check), r.returncode, r.stdout))
# common.sh's release branch, on a repository of its own, with the tracker and the part's body stubbed: nothing is booked or started
release = r"""
set -e; cd "$1"; git init -q . ; for m in one two; do git -c user.name=t -c user.email=t@t commit -q --allow-empty -m $m; done
export GATE_ROOT=$1 CLAUDE_CODE_HOST_SESSION_ID=t GATE_SEND=/dev/null GATE_CHECKOUT=/dev/null GATE_DRY=$1/run.sh GATE_ORCD=/dev/null
. "$2/common.sh"; GATE_DIR=$1; cp "$2/check_rows.py" .
curl() { echo '[{"name":"h","store_root":"/data1/efs/runs/<run>","mount_root":"/m/<run>"}]'; }
body() { :; }
part() { rm -f run.sh; printf 'row\tstatus\twhere\n%s\t%s\t%s\n' K1 $1 $(git rev-parse HEAD~1) > part7-rows.tsv
         (GATE_RELEASE=HEAD gate_main p7a h cluster 1 x body $2) > out 2>&1; }
! part devel HEAD~1 && grep -q 'is not GATE_RELEASE' out && [ ! -e run.sh ] || { echo "other commit not refused"; cat out; exit 1; }
! part PLACEHOLDER HEAD && grep -q '^STOP row K1' out && grep -q 'no part started' out && [ ! -e run.sh ] || { echo "row stop did not stop"; cat out; exit 1; }
part devel HEAD && grep -q '^echo "RESULT $PART $C $st (rc ' run.sh || { echo "release RESULT line is tagged or missing"; cat out; exit 1; }
# the stubs above are overrides: without GATE_DRY a release run refuses them, before anything is sent or booked
unset GATE_DRY; ! part devel HEAD && grep -q 'set by the caller: GATE_CHECKOUT GATE_SEND' out || { echo "stubbed booking not refused"; cat out; exit 1; }
# p7e.sh books for itself (no gate_main, no dry path): a release run of it refuses the same
! GATE_COORD=$1 GATE_RELEASE=HEAD bash "$2/p7e.sh" HEAD > out 2>&1 && grep -q 'set by the caller: GATE_COORD GATE_CHECKOUT GATE_SEND' out || { echo "p7e: stubbed booking not refused"; cat out; exit 1; }
"""
with tempfile.TemporaryDirectory() as tmp:
    r = subprocess.run(['bash', '-c', release, 'release', tmp, str(gate)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        sys.exit('common.sh release branch: rc %d\n%s' % (r.returncode, r.stdout))
# gate_sun_check's limit, and the parts whose cells set a deeper TMPDIR below the store: nothing is booked or started
paths = r"""
set -e; cd "$1"; git init -q .; git -c user.name=t -c user.email=t@t commit -q --allow-empty -m one; export GATE_ROOT=$1; . "$2/common.sh"
gate_sun_check /$(printf '%72s' | tr ' ' x) | grep -q ' 107 bytes' || { echo "107 refused"; exit 1; }
! gate_sun_check /$(printf '%73s' | tr ' ' x) > out || { echo "108 passed"; cat out; exit 1; }
printf '%s\n' '#!/bin/sh' "echo '[{\"name\":\"node9900\",\"store_root\":\"/data1/efs/runs/<run>\"},{\"name\":\"fcstor006\",\"store_root\":\"/data1/NN\"}]'" > curl
chmod +x curl; export PATH=$1:$PATH CLAUDE_CODE_HOST_SESSION_ID=t GATE_SEND=/dev/null GATE_CHECKOUT=/dev/null GATE_ORCD=/dev/null GATE_SLOT=09 GATE_DRY=$1/run.sh
repo=$2; part() { rm -f run.sh; GATE_HOST=$2 bash "$repo/$1.sh" HEAD > out 2>&1; }
! part p6b node9900 && grep -q 'would be 111 bytes' out && [ ! -e run.sh ] || { echo "6b on a /data1/efs/runs store not refused"; cat out; exit 1; }
part p6b fcstor006 && grep -q 'control socket path 105 bytes' out || { echo "6b on a slot store refused"; cat out; exit 1; }
part p6a node9900 && grep -q 'control socket path 107 bytes' out || { echo "6a on a /data1/efs/runs store refused"; cat out; exit 1; }
part p4 node9900 && grep -q 'control socket path 103 bytes' out || { echo "4 on a /data1/efs/runs store refused"; cat out; exit 1; }
! part p10c node9900 && grep -q 'would be 112 bytes' out && [ ! -e run.sh ] || { echo "10c on a /data1/efs/runs store not refused"; cat out; exit 1; }
part p10c fcstor006 && grep -q 'control socket path 106 bytes' out || { echo "10c on a slot store refused"; cat out; exit 1; }
"""
with tempfile.TemporaryDirectory() as tmp:
    r = subprocess.run(['bash', '-c', paths, 'paths', tmp, str(gate)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        sys.exit('gate_sun_check: rc %d\n%s' % (r.returncode, r.stdout))
# p4.sh and p10c.sh (TCP) name qualify.py's longest live gate in GATE_DEEPEST: a longer one added there fails here. The
# gates that only an RDMA cell runs make no path there
sys.path.insert(0, str(gate.parents[1]))
import qualify
live = [g.name for g in qualify.gates(qualify.default_plugins({}, [])) if g.fn.__qualname__.startswith('live_gate.')
        and g.name not in getattr(qualify, 'RDMA_ONLY', ())]
longest = max(map(len, live), default=0)
for script in ('p4.sh', 'p10c.sh'):
    named = re.search(r'^GATE_DEEPEST=\S*/live/o/([^/]+)/', (gate / script).read_text(), re.M)
    if not named or named[1] not in live or len(named[1]) < longest:
        sys.exit('%s: GATE_DEEPEST names %s; the longest live gate of qualify.py is %s (%d bytes)'
                 % (script, named and named[1], max(live, key=len, default=None), longest))
# p5.sh (RDMA) computes it from the matrix: k269's, or a longer -rdma twin of k13 or d5, which runs in <gate>/run/tmp
five = (gate / 'p5.sh').read_text()
code = five[five.index('GATE_DEEPEST='):five.index('gate_main p5')]
# the gate's own tree is a git archive without .git: p5's one `git show` is answered from the tree's matrix file
show = 'git() { [ "$3 $4" = "show HEAD:scripts/qualify_matrix.json" ] && cat "$2/scripts/qualify_matrix.json"; }; '
got = subprocess.run(['bash', '-c', show + 'GATE_ROOT=$1; set -- HEAD; ' + code + 'echo $GATE_DEEPEST', 'p5', str(gate.parents[2])],
                     capture_output=True, text=True).stdout.strip()
matrix = (gate.parents[1] / 'qualify_matrix.json').read_text()
twins = [x + '/run/tmp' for x in re.findall(r'"((?:k13|d5)-[a-z-]*-rdma)"', matrix)]
want = '/q3r/w/live/o/' + max(['k269-getattr-reuse/run'] + twins, key=len)
if got != want:
    sys.exit('p5.sh: GATE_DEEPEST is %r, the longest path of its matrix is %r' % (got, want))
# p6d.sh's count of the K109 cell's outcome lines: the four forms as the cell prints them pass; a missing, repeated or
# not-ok line, or a total that differs, does not
count = re.search(r'^gate_count_k109\(\) \{\n.*?\n\}\n', (gate / 'p6d.sh').read_text(), re.M | re.S)[0]
run1, run2 = 'stalled=1 run=%d stop_rc=0 exit=0 unmount_s=0.4 clean=1 ok=1\n  efs: line\n', 'stalled=2 run=1 stop_rc=1 exit=1 unmount_s=15.3 clean=0 ok=1\n'
stop = 'node 1 stopped with fence workers waiting on the stopped node 3: exit 0 in 4.2 s\n'
silent = 'silent2: node 1 stopped with an unmount handler waiting for two parked members: exit 0 in 0.2 s (limit 12 s) ok=1; unmount client exit 1\n'
forms = {'--runs 3 --refused 1': [run1 % 1, run1 % 2, run1 % 3, run2, 'PASS 4/4\n'], '--park --runs 1': [run1 % 1, stop, 'PASS 2/2\n'],
         '--sigstop --runs 1': [run1 % 1, stop, 'PASS 2/2\n'], '--silent2': [silent, 'PASS 1/1\n']}
with tempfile.TemporaryDirectory() as tmp:
    for form, lines in forms.items():
        bad = [lines[:i] + lines[i + 1:] for i in range(len(lines))] + [lines + lines[:1]]
        bad.append([l.replace(' ok=1', ' ok=0').replace('exit 0 in', 'exit 1 in') for l in lines])
        for case, text in enumerate([lines] + bad):
            (Path(tmp) / 'out').write_text(''.join(text) + 'kept /w\n')
            r = subprocess.run(['bash', '-c', count + 'gate_count_k109 "$1" "$2"', 'k109', tmp + '/out', form], stdout=subprocess.PIPE, text=True)
            if (r.returncode == 0) != (case == 0):
                sys.exit('p6d count [%s] case %d: rc %d %s' % (form, case, r.returncode, r.stdout))
# part 9: the take-over's build block exports the id its own check greps for. Run its export line, its `C=` line and
# its pattern as the remote shell gets them (C the full id, C12 as passed), with a daemon that prints what it was told.
build = (gate.parent / 'k475' / 'takeover.sh').read_text().split('# STEP:build', 1)[1].split('\nBODY\n', 1)[0].split('\n')
export = next(l for l in build if 'export EFS_GIT_ID=' in l).split('&& ', 1)[1]
last = next(l for l in build if 'efsd --version | grep ' in l)
pattern = last.split('grep ', 1)[1].split(' && ', 1)[0]
assign = [l for l in build if l == 'C=$C12']
script = '\n'.join([export.replace('\\$', '$')] + [l.replace('$C12', '"$C12"') for l in assign] +
                   ['echo "efsd $EFS_GIT_DESCRIBE (branch x)" | grep ' + pattern.replace('\\$', '$')])
r = subprocess.run(['bash', '-c', 'C=$1 C12=$2\n' + script, 'p9', 'a' * 40, 'a' * 12], stdout=subprocess.DEVNULL)
if r.returncode:
    sys.exit('p9 build block: the check does not accept the id the build was given:\n' + script)
# no test may run on fcstor010: no script a gate part can execute names it, so no default takes it. Scanned: every .py,
# .sh and .cmds under scripts/ and tests/, the Makefile and qualify_matrix.json, comments apart. NOT scanned, since
# no gate part runs them: the campaign folders and by-hand cluster, measure, stress and perf scripts below, and this
# file. One line is let through: standing_cluster.sh's self-test of refusing a host that is not a member.
root = gate.parents[2]
skip = tuple('scripts/evidence/%s/' % d for d in ('dw', 'orcd', 'task-ey', 'task-gd', 'u3', 'k753', 'gate-budget')) + (
    'tests/stress/', 'tests/perf/', 'tests/measure/lib.sh', 'tests/measure/w8_', 'tests/cluster.sh', 'tests/wipe_cluster.sh',
    'tests/preflight.sh', 'tests/run_tests.sh', 'tests/test_gate101_scripts.py')
ran = [f for d in ('scripts', 'tests') for f in (root / d).rglob('*') if f.suffix in ('.py', '.sh', '.cmds')]
ran += [root / 'Makefile', root / 'scripts/qualify_matrix.json']
ran = [f for f in ran if not str(f.relative_to(root)).startswith(skip)]
named = ['%s:%d' % (f.relative_to(root), n) for f in ran for n, l in enumerate(f.read_text(errors='replace').split('\n'), 1)
         if 'fcstor010' in l.split(' #')[0] and not l.lstrip().startswith('#') and 'expect 1 "wipe refuses non-member host"' not in l]
if len(ran) < 500 or named:
    sys.exit('a script a gate part can execute names fcstor010 (of %d files): %s' % (len(ran), sorted(named)))
# part 8 builds the 1.0.1 tree in the run: gate.sh compares it with the tag's tree before any step
cell = (gate.parent / 'compat101' / 'gate.sh').read_text()
need = ["ls-tree -r 'v1.0.1-alpha' -- Makefile include src deps tests scripts", 'gate_hooks.sh tree $old < $D/old-tree.txt || exit 1']
if not all(n in cell for n in need) or cell.index(need[1]) > cell.index('for s in \\$S'):
    sys.exit('gate.sh does not check its 1.0.1 tree against v1.0.1-alpha before its steps')
# K122 "rdma whole" by comparison (fable, Dec 28): made-up values, one deliberate miss for each condition of the ruling
sys.path.insert(0, str(gate))
import k122_judge as j
def log(t=0.5, eio=0, other=0, extra='', drop=None, content='PASS', replicas='PASS'):
    lines = ['writers=4 mode=whole elapsed=9.0s ops/s=99.0 EIO=%d other_errors=%d longest=%.2fs min_acked=250' % (eio, other, t),
             'longest call %.2fs, bound 1.00s (tag+pwrite+fsync or close timing only): %s' % (t, 'PASS' if t <= 1 else 'FAIL'),
             'final content check: %s (tags [(0, 1)], 131072 bytes)' % content, 'replicas identical: %s' % replicas, extra]
    return '\n'.join(l for i, l in enumerate(lines) if i != drop)
def arm(a, slow=10, t=0.5, last=None):
    logs = [log(1.5) if i < slow else log(t) for i in range(50)]
    if last is not None:
        logs[-1] = last
    return [(a, j.read_run(x)) for x in logs]
good = arm('base') + arm('head')
want = {'pass': (0, good),
        'content check': (1, arm('base') + arm('head', last=log(content='FAIL'))),
        'replica check': (1, arm('base') + arm('head', last=log(replicas='FAIL x'))),
        'more slow runs than 1.0.1': (1, arm('base') + arm('head', slow=24)),
        'median': (1, arm('base') + arm('head', t=0.63)),
        'a 30 s call': (1, arm('base', last=log(30.0)) + arm('head')),
        'an EIO': (1, arm('base') + arm('head', last=log(eio=1))),
        'another error': (1, arm('base', last=log(other=1)) + arm('head')),
        'a close error': (1, arm('base') + arm('head', last=log(extra='close writer=0 mount=/m/f seconds=0.1 failed: x'))),
        'a short count': (1, arm('base') + arm('head', last=log(extra="worker 0 failed: RuntimeError('short pwrite: 1 of 2')"))),
        'a log without counters': (3, arm('base') + arm('head', last=log(drop=0))),
        'a log without the longest call': (3, arm('base') + arm('head', last=log(drop=1))),
        'a run missing': (3, good[1:])}
got = {n: j.judge(rows)[0] for n, (_, rows) in want.items()}
if got != {n: w for n, (w, _) in want.items()}:
    sys.exit('k122_judge.py: %s' % got)
# p1b gets its source by tree, whose archive names no commit: its retag step must give run_fault_gate.py the tested one
body = (gate / 'p1b.sh').read_text()
step = body[body.index("python3 -c 'import sys,tarfile"):body.index('"$full" || return 1\n    start=')] + '"$full"'
with tempfile.TemporaryDirectory() as tmp:
    with tarfile.open(tmp + '/tree.tar', 'w') as t:
        t.add(gate / 'p1b.sh', 'Makefile')
    subprocess.run(['bash', '-c', 'D=$1 full=$2\n' + step, '-', tmp, 'a' * 40], check=True)
    with tarfile.open(tmp + '/src.tar') as t:
        assert t.pax_headers.get('comment') == 'a' * 40 and t.getnames() == ['Makefile'], 'p1b retag: %s' % t.pax_headers
assert 'runfresh="$STORE/$name" mountfresh="$(dirname "$MROOT")/$name"' in body, 'p1b: run and mount directory names'
# 6b prints each snapshot step beside 1.0.1's and flags one over 20 % slower
p6b = (gate / 'p6b.sh').read_text()
fn = p6b[p6b.index('p6b_steps() {'):p6b.index('\nPY\n}\n') + 6]
with tempfile.NamedTemporaryFile('w') as f:
    f.write('x four times; elapsed 9043 s\nINSTALLED a snapshot 122 s after resume\napplied every commit 4 s after\n')
    f.flush()
    out = subprocess.run(['bash', '-c', fn + 'p6b_steps "$1"', '-', f.name], check=True, capture_output=True, text=True).stdout
assert out.count('FINDING') == 1 and '9043 s, 1.0.1 6266 s: FINDING' in out and 'caught up after resume: not reached' in out, out
# 1b names a commit only from the object that hashes to it, and takes the tree from that object
tfn = body[body.index('p1b_tree() {'):body.index('\n}\n', body.index('p1b_tree() {')) + 3]
with tempfile.TemporaryDirectory() as tmp:   # a commit of its own: the tree under test may have no .git
    git = lambda *x: subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *x], cwd=tmp, check=True,
                                    capture_output=True).stdout
    git('init', '-q', '.')
    git('commit', '-q', '--allow-empty', '-m', 'one')
    obj = git('cat-file', 'commit', 'HEAD')
    head, tree = (git('rev-parse', x).decode().strip() for x in ('HEAD', 'HEAD^{tree}'))
for sha, want in ((head, tree + '\n'), ('a' * 40, '')):
    with tempfile.TemporaryDirectory() as tmp:
        got = subprocess.run(['bash', '-c', tfn + 'p1b_tree "$1" "$2" "$3"', '-', sha, base64.b64encode(obj).decode(),
                              tmp + '/o'], capture_output=True, text=True)
    assert got.stdout == want, ('p1b tree', sha, got)
assert 'FULL=$full' in (gate / 'common.sh').read_text() and 'full=$FULL' in body, 'p1b: no commit id from the runner'

# p7k122.sh's branches, run whole with a stub driver: within the bound, over it, wrong content, transport not named
K122 = (gate / 'p7k122.sh').read_text()
code = K122[K122.index('# k122_run TREE LOG'):K122.index('TR=rdma\ncase')]
STUB = """import os, sys
from pathlib import Path
case = os.environ['CASE']
if not Path('efs-fuse').exists():   # as the real driver, in a tree nobody built
    print('NOTRUN: needs FUSE'); sys.exit(0)
kept = Path(os.environ['TMPDIR'], 'kept%d' % os.getpid()); kept.mkdir()
tr = os.environ['EFS_TRANSPORT']
line = 'efsd: transport tcp (EFS_TRANSPORT=tcp)' if tr == 'tcp' else 'efsd: transport rdma: rdma on mlx5_0 (x)'
for n in ('n1', 'n2', 'n3', 'ma', 'mb'):
    (kept / (n + '.log')).write_text('' if case == 'unnamed' and n == 'mb' else line + chr(10))
slow = case in ('over', 'overbad', 'overtrial')
print('writers=4 mode=whole count=250 EIO=0 other_errors=0 longest=x')
print('longest call %.2fs, bound 1.00s (tag+pwrite+fsync or close timing only): %s' % (1.4 if slow else 0.5, 'FAIL' if slow else 'PASS'))
print('final content check: ' + ('FAIL' if case in ('content', 'overbad') else 'PASS'))
print('replicas identical: PASS')
print('kept %s' % kept)
sys.exit(1 if case in ('over', 'content', 'overbad', 'overtrial') else 0)
"""
for tr, case, want, built in (('rdma', 'good', 0, False), ('rdma', 'over', 3, True), ('rdma', 'overtrial', 3, False), ('rdma', 'content', 1, False),
                              ('rdma', 'overbad', 1, False),
                              ('rdma', 'unnamed', 3, False), ('tcp', 'good', 3, True)):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / 'T/scripts/evidence/k122-tail').mkdir(parents=True)
        (tmp / 'T/scripts/evidence/k122-tail/same_chunk_writers.py').write_text(STUB)
        (tmp / 'T/scripts/evidence/gate101').mkdir()
        (tmp / 'T/scripts/evidence/gate101/k122_judge.py').write_text((gate / 'k122_judge.py').read_text())
        (tmp / 'T/tests').mkdir()
        (tmp / 'T/tests/k33_daemons.py').write_text("HOST = '127.0.0.1'\n")
        sh = ('timeout() { shift 3; "$@"; }\n'
              'sed() { if [ "$1" = -i ]; then /usr/bin/sed "$2" "$3" > "$3.new" && mv "$3.new" "$3"; else /usr/bin/sed "$@"; fi; }\n'
              'python3() { if [ "$1" = -c ]; then echo SPACE stub; else %s "$@"; fi; }\n' % sys.executable +
              'make() { : > efs-fuse; }\ngate_build_check() { :; }\ngate_hooks() { :; }\n'
              'old101() { echo BUILT-101; mkdir -p $D/old/tests; cp $T/tests/k33_daemons.py $D/old/tests/; }\n' +
              code.replace('@TR@', tr).replace('@BASE@', 'b').replace('@BINS@', 'x') +
              'GATE_RELEASE=%s\n' % ('' if case == 'overtrial' else 'a' * 40) +
              'T=$1/T D=$1 STORE=$1 MROOT=$1/m RUNID=r PAIRS=1; %s body\n' %
              ('RDMA_DEV= RDMA_IP=' if tr == 'tcp' else 'RDMA_DEV=mlx5_0 RDMA_IP=10.0.0.1'))
        got = subprocess.run(['bash', '-c', sh, '-', str(tmp)], capture_output=True, text=True,
                             env=dict(os.environ, CASE=case, TMPDIR=str(tmp)))
        assert got.returncode == want and ('BUILT-101' in got.stdout) == built, (tr, case, got.returncode, got.stdout,
                                                                                 got.stderr)
        assert (tmp / 'logs/head-01.log').exists() == built and (tmp / 'first.log').exists() == (tr == 'rdma'), (tr, case)

# p7k121.sh's storm judge: errno and 30 s are FAIL, a missing line or no shrink is NOTRUN
K121 = (gate / 'p7k121.sh').read_text()
storm = K121[K121.index('k121_judge() {'):K121.index('\nPY\n}\n') + 6]
# the K121 session's kept run (fcstor004, k121arms2/u8-dbaea2267323/storm2.log, Dec 28 19:55), its printed lines
good = (
    'unlink: rounds 20 errno {} longest 0.13 s; truncate() shrinks 378 errno {} longest 0.03 s\n'
    'rename: rounds 20 errno {} longest 0.13 s; truncate() shrinks 385 errno {} longest 0.03 s\n'
    'chmod: rounds 20 errno {} longest 1.72 s; truncate() shrinks 941 errno {} longest 0.07 s\n'
    'utimens: rounds 20 errno {} longest 1.11 s; truncate() shrinks 1031 errno {} longest 0.11 s\n'
    'server: shrinks applied 2727, truncate looks refused 0, unlink/rename looks refused 20\n'
    'stat-lane-above: detections 0, extra ReadIndex calls 0 (last line of each member; 0 also on a build without the line), report-repack 0\n'
    'RESULT BASE: numbers only; on the repair an EBUSY the base does not have is a stop\n'
)
for name, text, rc, want in (('good', good, 0, 0), ('errno', good.replace('errno {}', "errno {'EIO': 1}", 1), 0, 1),
                             ('slow', good.replace('longest 0.03 s', 'longest 30.0 s', 1), 0, 1), ('hung', good, 124, 1),
                             ('missing', good.replace('chmod:', 'xhmod:'), 0, 3),
                             ('noshrink', good.replace('applied 2727', 'applied 0'), 2, 3)):
    with tempfile.NamedTemporaryFile('w') as f:
        f.write(text)
        f.flush()
        got = subprocess.run(['bash', '-c', storm + 'k121_judge "$1" "$2"', '-', f.name, str(rc)], capture_output=True,
                             text=True)
    assert got.returncode == want, ('storm', name, got.returncode, got.stdout, got.stderr)

# p7k121.sh's other arms: PASS needs exit 0 and RESULT PASS; exit 1 is FAIL; the rest is NOTRUN
arm = K121[K121.index('arm_judge() {'):K121.index('body() {')]
for rc, text, want in ((0, 'RESULT PASS: x\n', 0), (1, 'RESULT FAIL\n', 1), (1, 'Traceback\n', 1), (0, 'x\n', 3),
                       (2, 'RESULT NOTRUN: x\n', 3), (124, 'x\n', 3), (124, 'RESULT PASS: x\n', 3)):
    with tempfile.NamedTemporaryFile('w') as f:
        f.write(text)
        f.flush()
        got = subprocess.run(['bash', '-c', arm + 'arm_judge "$1" "$2"', '-', f.name, str(rc)])
    assert got.returncode == want, ('arm', rc, text, got.returncode)

print('PASS: gate101 readers check themselves (%d)' % (len(checks) + 13))
