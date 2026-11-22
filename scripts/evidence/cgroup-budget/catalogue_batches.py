#!/usr/bin/env python3
"""Bounded batches of a pinned canonical catalogue; not an uninterrupted gate.

prepare SOURCE OUTPUT reads the completed build's cmds.txt; batch OUTPUT ID
runs that batch. SOURCE must be an owned immutable qualification export.
Each batch has a fresh view and TMPDIR. The canonical Python scheduler runs
unchanged, with a Popen observer retaining complete per-command output.
"""
import collections
import hashlib
import json
import os
import pwd
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
from store_inspection import inspect_store

ROOT = Path('/tmp/efs-four-timeouts-20261122')
EVIDENCE = Path.home() / 'efs-artifacts/four-timeouts-20261122'
GENERATED = {'tmp', 'cmds.txt', 'cmds.raw', 'summary.txt', 'progress.txt',
             'timings.tsv', 'build.log', 'enum.log', 'build.failed', 'enum.failed'}

def digest(data):
    return hashlib.sha256(data).hexdigest()

def save(path, value):
    tmp = path.with_suffix(path.suffix + '.new')
    tmp.write_text(json.dumps(value, indent=2) + '\n')
    tmp.replace(path)

def commands(text):
    out, current = [], ''
    for line in text.split('\n'):
        current += ('\n' if current else '') + line
        if not line.endswith(chr(92)):
            if current.strip(): out.append(current)
            current = ''
    if current: raise ValueError('unfinished continued command')
    return out

def scheduler(source):
    data = (source / 'scripts/make_test_summary.sh').read_text()
    before, block = data.split('python3 - <<"EOP"\n', 1)
    block, after = block.rsplit('\nEOP', 1)
    if after.strip(): raise ValueError('unexpected runner suffix')
    return block

def partition(cmds, budgets):
    batches, pending, cost = [], [], 0
    def flush():
        nonlocal pending, cost
        if pending: batches.append(pending)
        pending, cost = [], 0
    for i, cmd in enumerate(cmds):
        seconds = budgets.get(cmd.split('\n')[0].strip(), 1)
        if re.fullmatch(r'python3 tests/test_e3_catchup.py [345]', cmd):
            flush(); batches.append([i]); continue
        if pending and (cost + seconds > 400 or len(pending) >= 96): flush()
        pending.append(i); cost += seconds
    flush()
    assert [i for batch in batches for i in batch] == list(range(len(cmds)))
    return batches

def check_owner():
    assert (Path(str(ROOT) + '.lock') / 'owner').read_text().strip() == 'four-timeouts-20261122-5a0'

def verify_source(source, manifest):
    for row in manifest['files']:
        path = source / row['path']
        data = os.readlink(path).encode() if row['mode'] == '120000' else path.read_bytes()
        actual = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
        if actual != row['blob']: raise ValueError('tracked source changed: ' + row['path'])


def prepare(source, out):
    check_owner()
    source = source.resolve()
    assert source.parent == ROOT and re.fullmatch('qualification-[0-9a-f]{9}', source.name)
    assert out.parent == EVIDENCE and not out.exists()
    manifest = json.loads((ROOT / ('source-tree-' + source.name.removeprefix('qualification-') + '.json')).read_text())
    verify_source(source, manifest)
    raw = (source / 'cmds.txt').read_bytes()
    cmds = commands(raw.decode())
    assert len(cmds) == 817, 'pinned catalogue changed; review before running'
    assert not (source / 'build.failed').exists() and not (source / 'enum.failed').exists()
    budgets = {}
    for line in (source / 'tests/budgets.tsv').read_text().splitlines():
        fields = line.split('\t')
        if len(fields) >= 3 and not line.startswith('#') and fields[1].replace('.', '', 1).isdigit():
            budgets[fields[0].strip()] = float(fields[1]) if len(fields) >= 5 and fields[4] == 'test-long' else 1
    out.mkdir()
    (out / 'catalogue.txt').write_bytes(raw)
    save(out / 'source-tree.json', manifest)
    block = scheduler(source)
    (out / 'canonical-scheduler.py').write_text(block)
    plan = {'partition_policy': 'recipe order; <=96 commands and <=400 planning seconds; fast commands cost1 for partitioning only; original scheduler budgets/timeouts unchanged; each E3 catch-up alone',
            'source': source.name.removeprefix('qualification-'), 'source_path': str(source),
            'source_commit': manifest['commit'],
            'binaries': {name: digest((source/name).read_bytes()) for name in ('efsd','efs-fuse','efs-mgmt')},
            'catalogue_sha256': digest(raw), 'scheduler_sha256': digest(block.encode()),
            'commands': [{'id': i, 'command': c, 'sha256': digest(c.encode())} for i,c in enumerate(cmds)],
            'batches': partition(cmds, budgets),
            'scope': 'batched exact catalogue; not uninterrupted-run or gate-time evidence'}
    save(out / 'plan.json', plan)
    print(json.dumps({'batches': len(plan['batches']), 'commands': len(cmds),
                      'ids': plan['batches'], 'catalogue_sha256': plan['catalogue_sha256']}))

def observed_scheduler(block, cmds, ids, out):
    """Run the unchanged canonical scheduler; observe only its direct children."""
    original = subprocess.Popen
    waiting = collections.defaultdict(collections.deque)
    for local, cmd in enumerate(cmds): waiting[cmd].append((local, ids[local]))
    lock = threading.Lock()
    class Observed:
        def __init__(self, args, *a, **kw):
            assert args[:2] == ['bash', '-c'] and len(args) == 3
            with lock:
                assert waiting[args[2]], 'unplanned or duplicate command launch'
                self.local, self.global_id = waiting[args[2]].popleft()
            self.child = original(args, *a, **kw)
        def __getattr__(self, name): return getattr(self.child, name)
        def communicate(self, *a, **kw):
            stdout, stderr = self.child.communicate(*a, **kw)
            raw = stdout if isinstance(stdout, bytes) else (stdout or '').encode()
            (out / ('command-%04d.log' % self.global_id)).write_bytes(raw)
            marks = [line for line in raw.decode(errors='replace').splitlines()
                     if re.search(r'\b(NOTRUN|SKIP)\b', line)]
            save(out / ('command-%04d.json' % self.global_id),
                 {'id': self.global_id, 'local_id': self.local, 'exit': self.child.returncode,
                  'output_sha256': digest(raw), 'markers': marks})
            return stdout, stderr
    subprocess.Popen = Observed
    try:
        try: exec(compile(block, '<unchanged-canonical-scheduler>', 'exec'), {'__name__': '__main__'})
        except SystemExit as end: return int(end.code or 0)
        raise RuntimeError('scheduler did not return its verdict')
    finally: subprocess.Popen = original

def run_worker(out, index):
    plan = json.loads((out / 'plan.json').read_text()); ids = plan['batches'][index]
    block = (out / 'canonical-scheduler.py').read_text()
    assert digest(block.encode()) == plan['scheduler_sha256']
    selected = [plan['commands'][i]['command'] for i in ids]
    assert commands(Path('cmds.txt').read_text()) == selected
    return observed_scheduler(block, selected, ids, out / ('batch-%03d' % index))

def connection_helper(comm, text, cgroup, uid, user=None):
    """Recognize protected login helpers outside any owned test unit."""
    prefix = '/user.slice/user-%d.slice/' % uid
    if comm == '(sd-pam)' and text.strip() == '(sd-pam)':
        return cgroup.strip() == '0::' + prefix + 'user@%d.service/init.scope' % uid
    if comm == 'sshd-session':
        if user is None: user = pwd.getpwuid(uid).pw_name
        identity = re.fullmatch(r'sshd-session: ' + re.escape(user) + r'(?:@notty)?\s*', text)
        return bool(identity and re.fullmatch('0::' + re.escape(prefix) + r'session-[0-9]+\.scope', cgroup.strip()))
    return False


def owned_processes(paths, external=None):
    """Refuse pruning on a path-referencing process or unreadable same-user process."""
    matches = []
    if external is None: external = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid(): continue
        text = ''
        try:
            if entry.stat().st_uid != os.getuid(): continue
            text = (entry / 'cmdline').read_bytes().decode(errors='replace').replace('\0', ' ')
            links = []
            for name in ('cwd', 'exe'):
                try: links.append(os.readlink(entry / name))
                except FileNotFoundError: pass
            for fd in (entry / 'fd').iterdir():
                try: links.append(os.readlink(fd))
                except FileNotFoundError: pass
            if any(str(p) in text or any(str(p) in x for x in links) for p in paths):
                matches.append({'pid': int(entry.name), 'command': text})
        except (FileNotFoundError, ProcessLookupError): continue
        except PermissionError:
            try:
                comm = (entry/'comm').read_text().strip()
                group = (entry/'cgroup').read_text()
                helper = connection_helper(comm, text, group, os.getuid())
            except (FileNotFoundError, ProcessLookupError): continue
            except OSError: helper = False
            if helper and not any(str(p) in text for p in paths):
                external.append({'pid':int(entry.name),'comm':comm,'command':text,'cgroup':group,
                                 'scope':'protected connection helper outside test unit; not inspected or changed'})
            else: matches.append({'pid': int(entry.name), 'command':text,'error': 'unreadable same-user process'})
    return matches

def quiescent_unit(state, read_procs=None):
    fields = dict(line.split('=',1) for line in state.splitlines() if '=' in line)
    if fields.get('MainPID') != '0' or fields.get('ActiveState') not in ('inactive','failed'):
        return False
    group = fields.get('ControlGroup')
    if group is None: return False
    if not group: return True
    if not re.fullmatch(r'/user\.slice/user-[0-9]+\.slice/user@[0-9]+\.service/app\.slice/efs-four-timeouts-20261122-batch-[0-9a-f]{9}-[0-9]{3}\.service',group):
        return False
    if read_procs is not None: return not read_procs(group).strip()
    root=Path('/sys/fs/cgroup')/group.lstrip('/')
    def refuse(error): raise error
    try:
        root.stat()
        for directory, _, files in os.walk(root, onerror=refuse):
            if 'cgroup.procs' not in files: return False
            if (Path(directory)/'cgroup.procs').read_text().strip(): return False
        return True
    except FileNotFoundError:
        return not root.exists()


def batch(out, index):
    check_owner()
    plan = json.loads((out / 'plan.json').read_text()); source = Path(plan['source_path'])
    assert digest((out / 'catalogue.txt').read_bytes()) == plan['catalogue_sha256']
    assert scheduler(source).encode() == (out / 'canonical-scheduler.py').read_bytes()
    verify_source(source, json.loads((out / 'source-tree.json').read_text()))
    ids = plan['batches'][index]; dest = out / ('batch-%03d' % index); dest.mkdir()
    scratch = ROOT / ('batch-' + plan['source'] + '-%03d' % index); scratch.mkdir()
    view = scratch / 'view'; view.mkdir(); tmp = scratch / 'scratch'; tmp.mkdir()
    for item in source.iterdir():
        if item.name not in GENERATED and item.name != '.git': (view / item.name).symlink_to(item)
    (view / 'tmp').mkdir()
    (view / 'cmds.txt').write_text('\n'.join(plan['commands'][i]['command'] for i in ids) + '\n')
    unit = 'efs-four-timeouts-20261122-batch-%s-%03d' % (plan['source'], index)
    assert subprocess.run(['systemctl','--user','show',unit,'-p','LoadState','--value'],capture_output=True,text=True).stdout.strip() == 'not-found'
    done = threading.Event(); faults = []
    def guard():
        while not done.wait(2):
            try:
                lease = json.loads((ROOT / 'lease.json').read_text())
                assert lease['allow_write'] and lease['valid_until'] > time.time(), 'lease'
                assert shutil.disk_usage(ROOT).free > 5*1024**3 and shutil.disk_usage('/').free > 1024**3, 'disk floor'
                mem = dict(x.split(':',1) for x in Path('/proc/meminfo').read_text().splitlines())
                assert int(mem['MemAvailable'].split()[0]) > 204800, 'memory floor'
                receipt = inspect_store(scratch); save(dest / 'last-store-inspection.json', receipt)
                assert receipt['ok'] and receipt['bytes'] < 6*1024**3, 'store inspection/bound'
            except Exception as error:
                faults.append(repr(error)); save(dest / 'guard-failure.json', faults)
                subprocess.run(['systemctl','--user','stop',unit], timeout=50); return
    env = ['EFS_TEST_JOBS=8','EFS_BUILD_SECONDS=0','TMPDIR='+str(tmp),
           'EFS_FUSE_PREFIX='+str(ROOT/'fuse-prefix'),
           'PKG_CONFIG_PATH='+str(ROOT/'fuse-prefix/lib/pkgconfig'),
           'LD_LIBRARY_PATH='+str(ROOT/'fuse-prefix/lib'),
           'EFS_GIT_ID='+plan['source'], 'EFS_GIT_BRANCH=isolated-cgroup-budget',
           'EFS_GIT_DESCRIBE='+plan['source']+'-isolated']
    cmd = ['systemd-run','--user','--wait','--pipe','--unit='+unit,'-p','Type=exec',
           '-p','RuntimeMaxSec=1200','-p','MemoryMax=2G','-p','CPUQuota=200%',
           '-p','KillMode=control-group','-p','TimeoutStopSec=45','--working-directory='+str(view)]
    cmd += ['--setenv='+x for x in env] + [sys.executable, str(Path(__file__).resolve()), 'worker', str(out), str(index)]
    thread = threading.Thread(target=guard, daemon=True); thread.start(); started = time.time()
    try:
        with (dest / 'runner.log').open('xb') as log: result = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=1260)
    finally: done.set(); thread.join(55)
    for name in ('summary.txt','progress.txt','timings.tsv','cmds.txt'):
        if (view/name).exists(): shutil.copy2(view/name,dest/name)
    for log in (view/'tmp').glob('fail-*.log'):
        assert log.is_file() and not log.is_symlink()
        shutil.copy2(log, dest/log.name)
    mounts = [line for line in Path('/proc/self/mountinfo').read_text().splitlines() if str(scratch) in line]
    external = []
    procs = owned_processes([scratch], external)
    unit_state = subprocess.run(['systemctl','--user','show',unit,'-p','ActiveState','-p','MainPID','-p','ControlGroup'],capture_output=True,text=True,check=True).stdout
    summary = (dest/'summary.txt').read_text() if (dest/'summary.txt').exists() else ''
    records = [json.loads(p.read_text()) for p in dest.glob('command-*.json')]
    covered = sorted(r['id'] for r in records)
    closed = not mounts and not procs and quiescent_unit(unit_state)
    # A command with SKIP/NOTRUN is retained as limited evidence, never plain PASS.
    for record in records:
        record['status'] = 'FAIL' if record['exit'] else ('NOTRUN' if any('NOTRUN' in m for m in record['markers']) else 'SKIP' if record['markers'] else 'PASS')
    verify_source(source, json.loads((out / 'source-tree.json').read_text()))
    complete = covered == sorted(ids) and len(records) == len(ids) and bool(summary)
    verdict = 'BATCH_COMPLETE' if complete and result.returncode == 0 and not faults and closed else 'FAIL_OR_INCOMPLETE'
    receipt = {'batch':index,'ids':ids,'source':plan['source'],'command':cmd,'seconds':time.time()-started,
               'exit':result.returncode,'summary':summary,'records':records,'guard_failures':faults,
               'mounts':mounts,'processes':procs,'external_connection_helpers':external,'unit':unit_state,
               'tooling_sha256':digest(Path(__file__).read_bytes()),'closed':closed,'verdict':verdict}
    save(dest/'result.json',receipt)
    # Only successful, closed, entirely owned batch scratch; failed data stays.
    if verdict == 'BATCH_COMPLETE':
        assert scratch.parent == ROOT and not scratch.is_symlink() and scratch.stat().st_uid == os.getuid()
        shutil.rmtree(scratch)
        (dest/'PRUNED.txt').write_text('Removed only closed successful batch view/scratch: '+str(scratch)+'\nLogs, command receipts, identity and summary retained.\n')
    print(json.dumps({'batch': index, 'verdict': verdict, 'closed': closed, 'summary': summary.splitlines()[:1]}), flush=True)

def recheck_closure(out, index):
    """Append closure evidence; never overwrite the original refused receipt."""
    check_owner()
    plan = json.loads((out/'plan.json').read_text())
    dest = out/('batch-%03d'%index)
    assert not (dest/'closure-followup.json').exists()
    original = json.loads((dest/'result.json').read_text())
    assert original['batch'] == index and original['ids'] == plan['batches'][index]
    scratch = ROOT/('batch-' + plan['source'] + '-%03d'%index)
    unit = 'efs-four-timeouts-20261122-batch-%s-%03d'%(plan['source'],index)
    mounts = [line for line in Path('/proc/self/mountinfo').read_text().splitlines() if str(scratch) in line]
    external=[]; procs=owned_processes([scratch],external)
    state=subprocess.run(['systemctl','--user','show',unit,'-p','ActiveState','-p','MainPID','-p','ControlGroup'],capture_output=True,text=True,check=True).stdout
    closed=not mounts and not procs and quiescent_unit(state)
    verify_source(Path(plan['source_path']),json.loads((out/'source-tree.json').read_text()))
    receipt={'original_sha256':digest((dest/'result.json').read_bytes()),'closed':closed,
             'mounts':mounts,'processes':procs,'unit':state,'external_connection_helpers':external,
             'tooling_sha256':digest(Path(__file__).read_bytes()),'scratch':'retained with original refusal evidence'}
    save(dest/'closure-followup.json',receipt)
    print(json.dumps(receipt),flush=True)


def summarize(out):
    plan = json.loads((out/'plan.json').read_text())
    results = []
    missing = []
    for i, ids in enumerate(plan['batches']):
        p = out/('batch-%03d' % i)/'result.json'
        if not p.exists(): missing.append(i); continue
        row = json.loads(p.read_text())
        assert row['batch'] == i and row['ids'] == ids and row['source'] == plan['source']
        followup = p.parent/'closure-followup.json'
        if followup.exists():
            closure=json.loads(followup.read_text())
            assert closure['original_sha256'] == digest(p.read_bytes())
            # Original execution must already be complete and successful.
            successful=(row['exit']==0 and not row['guard_failures'] and
                        sorted(r['id'] for r in row['records'])==sorted(ids) and
                        bool(re.match(r'^TOTAL [1-9][0-9]* FAIL 0 NOTRUN [0-9]+ STATUS (PASS|COMPLETE) ',row['summary'])))
            row['closure_followup']=closure
            if successful and closure['closed']:
                row['original_verdict']=row['verdict'];row['verdict']='BATCH_COMPLETE'
        results.append(row)
    records = [r for result in results for r in result['records']]
    counts = collections.Counter(r['id'] for r in records)
    duplicate = [i for i,n in counts.items() if n != 1]
    omitted = sorted(set(range(len(plan['commands']))) - set(counts))
    assert not (set(counts) - set(range(len(plan['commands'])))), 'foreign command id'
    verdict = ('BATCHED_COMPLETE' if not missing and not omitted and not duplicate
               and all(r['verdict'] == 'BATCH_COMPLETE' for r in results)
               else 'FAIL_OR_INCOMPLETE')
    result = {'source': plan['source_commit'], 'catalogue_sha256':plan['catalogue_sha256'],
              'verdict': verdict, 'total':len(plan['commands']), 'observed':len(records),
              'status_counts':dict(collections.Counter(r['status'] for r in records)),
              'missing_batches':missing,'omitted_ids':omitted,'duplicate_ids':duplicate,
              'results':results,'scope':plan['scope']}
    save(out/'aggregate.json',result)
    print(json.dumps({k:v for k,v in result.items() if k != 'results'}),flush=True)


if __name__ == '__main__':
    mode = sys.argv[1]
    if mode == 'prepare': prepare(Path(sys.argv[2]), Path(sys.argv[3]))
    elif mode == 'batch': batch(Path(sys.argv[2]), int(sys.argv[3]))
    elif mode == 'worker': sys.exit(run_worker(Path(sys.argv[2]), int(sys.argv[3])))
    elif mode == 'summarize': summarize(Path(sys.argv[2]))
    elif mode == 'recheck': recheck_closure(Path(sys.argv[2]), int(sys.argv[3]))
    else: raise SystemExit('unknown mode')
