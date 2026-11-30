"""Cold replay of metadata whose KV is durable but applied markers are old."""
import hashlib,json,os,re,time,subprocess
from pathlib import Path

def daemon_identities(processes):
    """Read only the four live children owned by the current harness start()."""
    assert len(processes)==4 and len({p.pid for p in processes})==4, 'expected four owned daemon processes'
    identities=[]
    for proc in processes:
        assert proc.poll() is None, ('owned daemon exited',proc.pid)
        command=Path(f'/proc/{proc.pid}/cmdline').read_bytes()
        expected=b'\0'.join(os.fsencode(arg) for arg in proc.args)+b'\0'
        assert command==expected, ('owned daemon command changed',proc.pid)
        env=dict(x.split('=',1) for x in Path(f'/proc/{proc.pid}/environ').read_text().split('\0') if '=' in x)
        assert proc.poll() is None, ('owned daemon exited during identity read',proc.pid)
        identities.append(dict(pid=proc.pid,command=command.replace(b'\0',b' ').decode(),
            applied_interval_ms=env.get('EFS_RAFT_APPLIED_INTERVAL_MS','10'),fault_scope=env.get('EFS_TEST_APPLIED_FAULT'),
            preload=env.get('LD_PRELOAD')))
    return identities


GROUPS = (0, 2)
# Launch order 0,1,3,2 forms endpoint+3 as member 3; it hosts both groups.
TARGET = 3


def marker_hints(root):
    """Validate current optional complemented hints; absence is provisional zero.

    A missing file is accepted for recovery only after validate_cursor_proof
    establishes the stopped follower's durable atomic KV frontier.
    """
    records = {}
    for group in GROUPS:
        try:
            record = (root/'mdraft'/('applied.%d' % group)).read_bytes()
        except FileNotFoundError:
            record = None
        if record is not None:
            assert len(record) == 16, ('invalid applied hint length', group, len(record))
            index = int.from_bytes(record[:8], 'big')
            check = int.from_bytes(record[8:], 'big')
            assert check == index ^ ((1 << 64)-1), ('invalid applied hint complement', group)
        records[group] = record
    return records


def hint_indexes(records):
    return {group: int.from_bytes(record[:8], 'big') if record is not None else 0
            for group, record in records.items()}


def validate_cursor_proof(text, old, frontiers):
    """The native reader validates each cold KV cursor's complemented encoding."""
    rows = [line.split() for line in text.splitlines()]
    assert all(len(row) == 2 for row in rows), ('invalid cold cursor rows', rows)
    pairs = [(int(group), int(index)) for group, index in rows]
    cursors = dict(pairs)
    assert len(pairs) == len(cursors) == len(GROUPS) and set(cursors) == set(GROUPS), cursors
    assert set(old) == set(frontiers) == set(GROUPS), (old, frontiers)
    for group in GROUPS:
        cursor = cursors[group]
        commit, applied = frontiers[group]
        assert 0 <= applied <= commit, ('invalid applied frontier', group, frontiers[group])
        assert 0 < cursor < 1 << 64 and cursor > old[group], ('cursor did not advance beyond hint', group, cursor, old[group])
        assert cursor >= applied, ('cold cursor does not cover applied mutations', group, cursor, applied)
    return cursors


def follower_status(text):
    """Parse complete hosted-group status without accepting absent/zero rows."""
    header = re.search(r'^node (\d+) root=', text, re.M)
    rows = re.findall(r'^\s*group (\d+) hosted=(\d+) role=([\w-]+) leader=(-?\d+) term=\d+ '
                      r'commit=(\d+) applied=(\d+) voters=(0x[0-9a-f]+) joint=(\d+) retired=(\d+)', text, re.M)
    assert header and len(rows)==2 and {int(row[0]) for row in rows}==set(GROUPS), ('incomplete follower status', text)
    groups = {int(g): dict(hosted=int(h), role=role, leader=int(leader), commit=int(c), applied=int(a),
                          voters=int(v,16), joint=int(j), retired=int(r))
              for g,h,role,leader,c,a,v,j,r in rows}
    ready = all(row['hosted']==1 and row['role']=='FOLLOWER' and not row['joint'] and not row['retired']
                and row['commit']>0 and row['applied']==row['commit'] for row in groups.values())
    return dict(node_id=int(header[1]), groups=groups, ready=ready)


def fault_identity(processes, identities, endpoint, root, work):
    selected = [i for i, proc in enumerate(processes) if endpoint in proc.args]
    assert len(selected)==1, ('fault endpoint must identify one owned daemon', endpoint)
    index = selected[0]
    identity = identities[index]
    stores = (str(root), str(root/'storage0')+','+str(root/'storage1'))
    assert any(store in processes[index].args for store in stores), ('fault store mismatch', endpoint, root)
    assert identity['fault_scope']==str(work/'applied-marker-fault'), ('fault scope mismatch', identity)
    assert identity['preload']==str(work/'applied-checkpoint-fault.so'), ('fault preload mismatch', identity)
    return dict(identity, endpoint=endpoint, physical_root=str(root), fixture_index=TARGET)


def follower_transfers(statuses, target):
    """Plan pre-fault transfers using actual member IDs, never fixture order."""
    assert len(statuses)==4 and len({s['node_id'] for s in statuses})==4, 'incomplete owned membership'
    selected=statuses[target]
    assert all(row['hosted']==1 for row in selected['groups'].values()), 'fault target must host both groups'
    def caught(status):
        return all(row['hosted']==1 and row['role'] in ('LEADER','FOLLOWER')
                   and not row['joint'] and not row['retired']
                   and row['commit']>0 and row['applied']==row['commit']
                   for row in status['groups'].values())
    if not caught(selected):return []
    alternates=[s for i,s in enumerate(statuses) if i!=target and caught(s)]
    transfers=[]
    for group,row in selected['groups'].items():
        if row['role']!='LEADER':continue
        assert row['leader']==selected['node_id']-1, ('leader ID basis mismatch',selected)
        choices=[s for s in alternates if s['groups'][group]['role']=='FOLLOWER']
        if choices:transfers.append((group,choices[0]['node_id']))
    return transfers


def place_follower(mgmt,endpoints,target,env,report,seconds=60):
    """Checked operator setup, entirely within the existing admission budget."""
    end=time.monotonic()+seconds
    transfers=[]
    def command(argv):
        remaining=end-time.monotonic()
        assert remaining>0, 'dual-group follower admission timed out'
        return subprocess.run([str(mgmt),*argv],env=env,capture_output=True,text=True,timeout=remaining)
    while time.monotonic()<end:
        texts=[];statuses=[]
        for endpoint in endpoints:
            result=command(['raft-status',endpoint])
            assert result.returncode==0, ('owned raft-status failed',endpoint,result.stdout,result.stderr)
            texts.append(result.stdout);statuses.append(follower_status(result.stdout))
        selected=statuses[target]
        report(dict(selected,owned_status=texts,transfers=list(transfers)))
        if selected['ready']:return selected
        for group,member in follower_transfers(statuses,target):
            result=command(['raft-step-down',endpoints[target],str(group),str(member)])
            transfers.append(dict(group=group,target_member=member,rc=result.returncode,
                                  stdout=result.stdout,stderr=result.stderr))
            report(dict(selected,owned_status=texts,transfers=list(transfers)))
            assert result.returncode==0 or re.search(r'\brc=-13\b',result.stdout), ('leadership transfer refused',transfers[-1])
        remaining=end-time.monotonic()
        if remaining>0:time.sleep(min(.25,remaining))
    raise AssertionError('dual-group follower admission timed out')


def exercise(args,work,roots,mount,run,start,stop,mount_client,unmount,wait,drained,servers,env):
    cursor_mode=os.environ.get('EFS_TEST_CURSOR_CHECKPOINT')=='1'
    target=TARGET;mgmt=Path(__file__).resolve().parents[2]/'efs-mgmt'
    identities=daemon_identities(servers)
    assert len(identities)==4 and all(x['applied_interval_ms']==os.environ.get('EFS_RAFT_APPLIED_INTERVAL_MS','10') for x in identities),identities
    (work/'applied-checkpoint-processes.json').write_text(json.dumps(identities,indent=2))
    endpoint=f'127.0.0.1:{args.port+target}'
    selected_identity=fault_identity(servers,identities,endpoint,roots[target],work)
    fault_log=work/f'n{target+1}.log'

    def states(node):
        text=run([mgmt,'raft-status',f'127.0.0.1:{args.port+node}'],capture_output=True,text=True).stdout
        return {int(g):(int(c),int(a)) for g,c,a in re.findall(r'group (\d+).*?commit=(\d+) applied=(\d+)',text)}
    def checkpoints():
        return marker_hints(roots[target])
    root=mount/'checkpoint-replay';root.mkdir();parent_ino=root.stat().st_ino;warm=root/'warm';warm.write_bytes(b'checkpoint baseline')
    endpoints=[f'127.0.0.1:{args.port+i}' for i in range(len(roots))]
    owned_endpoints=[str(proc.args[proc.args.index('--listen')+1]) if '--listen' in proc.args
                     else str(proc.args[1]) for proc in servers]
    assert len(owned_endpoints)==len(set(owned_endpoints))==4 and set(owned_endpoints)==set(endpoints), 'owned endpoint mismatch'
    def report_admission(admission):
        selected_identity.update(admission)
        (work/'applied-checkpoint-admission.json').write_text(json.dumps(selected_identity,indent=2))
    admission=place_follower(mgmt,endpoints,target,env,report_admission)
    assert admission['ready'], admission
    time.sleep(1.2)
    baseline=checkpoints();old=hint_indexes(baseline)
    fault_log_start=len(fault_log.read_text())
    gate=work/'applied-marker-fault';gate.touch()
    expected={};manifest=[]
    for i in range(8):
        first=root/f'original-{i}';final=root/f'renamed-{i}';link=root/f'linked-{i}'
        body=hashlib.sha256(str(i).encode()).digest()*128
        with first.open('xb') as out:out.write(body);out.flush();os.fsync(out.fileno())
        first.rename(final);os.link(final,link);os.chmod(final,0o640)
        with final.open('r+b') as out:out.truncate(1024+i);out.flush();os.fsync(out.fileno())
        body=body[:1024+i];expected[i]=body
        st=final.stat();assert st.st_nlink==2,('pre-crash nlink',i,st.st_nlink)
        manifest.append(dict(i=i,ino=st.st_ino,size=len(body),nlink=st.st_nlink,sha256=hashlib.sha256(body).hexdigest()))
    (work/'applied-checkpoint-before.json').write_text(json.dumps(manifest,indent=2))
    removed=root/'removed';removed.write_bytes(b'must remain absent');removed.unlink()
    def caught():
        follower=states(target)
        leaders={}
        for node in (0,1):
            for g,(c,a) in states(node).items():leaders[g]=max(c,leaders.get(g,0))
        return bool(follower) and all(a>=leaders[g] for g,(c,a) in follower.items())
    wait(caught,'checkpoint follower applied all retained-tail mutations',90)
    assert checkpoints()==baseline,'marker advanced despite injected write failure'
    before=states(target)
    assert set(before)==set(GROUPS), ('missing applied mutation frontier', before)
    assert any(a>old[g] for g,(c,a) in before.items()),'no uncheckpointed tail established'
    unmount();assert checkpoints()==baseline
    stop(crash=True) # Private fixture only: do not force a final marker.
    assert checkpoints()==baseline,'marker changed before private crash completed'
    marker_write_eio='test-applied-marker: retaining checkpoint' in fault_log.read_text()[fault_log_start:]
    # Current durable atomic cursors can legitimately elide every external
    # marker write. Prove that path from the stopped follower, never from a
    # leader-served FUSE read or an in-memory reported index.
    source=mgmt.parent;reader=work/'applied-checkpoint-cursor-read'
    run(['cc','-Wall','-Wextra','-Werror','-I'+str(source/'include'),
         source/'tests/live/applied_checkpoint_read.c',source/'libefs.a',
         '-pthread','-lm','-ldl','-libverbs','-o',reader])
    cold=run([reader,roots[target]/'mdraft/kv','--cursor'],capture_output=True,text=True).stdout
    (work/'applied-checkpoint-cold-cursor.txt').write_text(cold)
    cursor_proof=validate_cursor_proof(cold,old,before)
    gate.unlink();start();mount_client()
    wait(lambda:all(c==a for c,a in states(target).values()),'cold checkpoint follower replay',90)
    for i,body in expected.items():
        final=root/f'renamed-{i}';link=root/f'linked-{i}'
        assert not (root/f'original-{i}').exists()
        assert final.read_bytes()==body and link.read_bytes()==body
        a=final.stat();b=link.stat()
        with (work/'applied-checkpoint-cold-stat.jsonl').open('a') as out:
            out.write(json.dumps(dict(i=i,expected=manifest[i],ino=a.st_ino,linked=b.st_ino,nlink=a.st_nlink,mode=a.st_mode&0o777,size=a.st_size))+'\n')
        assert a.st_ino==b.st_ino==manifest[i]['ino'] and a.st_nlink==2,('cold inode/nlink',i,a.st_ino,b.st_ino,a.st_nlink,manifest[i])
        assert a.st_mode&0o777==0o640
    assert not removed.exists() and warm.read_bytes()==b'checkpoint baseline'
    # A leader-served FUSE read alone cannot establish the follower's KV.
    unmount();stop()
    source=mgmt.parent;reader=work/'applied-checkpoint-read'
    run(['cc','-Wall','-Wextra','-Werror','-I'+str(source/'include'),
         source/'tests/live/applied_checkpoint_read.c',source/'libefs.a',
         '-pthread','-lm','-ldl','-libverbs','-o',reader])
    cold=run([reader,roots[target]/'mdraft/kv',str(parent_ino)],capture_output=True,text=True).stdout
    (work/'applied-checkpoint-cold-kv.txt').write_text(cold)
    rows=[list(map(int,line.split())) for line in cold.splitlines()];assert len(rows)==8
    for i,ino,linked,nlink,mode,size in rows:
        assert ino==linked==manifest[i]['ino'] and nlink==2 and mode==0o640 and size==1024+i
    start();mount_client()
    for p in root.iterdir():p.unlink()
    root.rmdir();wait(drained,'checkpoint replay deletion queues drained',180)
    (work/'applied-checkpoint-replay.json').write_text(json.dumps(dict(
        follower_node=selected_identity['node_id'],follower_fixture_index=target,
        follower_endpoint=endpoint,follower_physical_root=str(roots[target]),
        marker_write_EIO=marker_write_eio,cursor_checkpoint=True,
        cursor_mode_requested=cursor_mode,
        recovery_proof='marker-write-EIO-and-atomic-KV-cursor' if marker_write_eio else 'atomic-KV-cursor-without-observed-marker-write',
        cold_cursor=cursor_proof,old_markers=old,before_crash=before,
        marker_hints_present={g:baseline[g] is not None for g in GROUPS},
        replayed=manifest,cold_exact_payloads=True,rename_link_mode_truncate_delete=True,
        follower_offline_cold_KV=True,private_cluster_SIGKILL=True,physical_power_loss=False),indent=2))
    print('applied recovery checkpoint: cold rename/link/mode/truncate/delete and exact payload replay PASS',flush=True)
