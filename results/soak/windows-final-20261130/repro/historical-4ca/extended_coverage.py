#!/usr/bin/env python3
"""Run04 supplemental coverage: identity, full peer suite, remount persistence.
One round every4800s; complete receipts and original failures retained. All
mounts/units are fresh task-owned resources. No system settings/accounts edited.
"""
import collections,json,os,pathlib,shutil,subprocess,sys,time
from continuous_coverage import run_suite,parse_results,save
INTERVAL=4800

def call(cmd,timeout=60,cwd=None):
    p=subprocess.run([str(x) for x in cmd],cwd=cwd,capture_output=True,text=True,timeout=timeout)
    if p.returncode:raise RuntimeError(str(cmd)+': '+p.stdout[-600:]+p.stderr[-600:])
    return p

def finish_owned_service(unit,caller=call):
    """Join the existing stop job, not a snapshot of the wrapper's poll loop."""
    def collected():
        return caller(['systemctl','show',unit,'-p','LoadState','--value']).stdout.strip()=='not-found'
    # Called only after client.sh stop succeeded and the mount disappeared.
    # A successful transient wrapper may already have been garbage-collected.
    if collected():return
    try:caller(['systemctl','stop',unit])
    except RuntimeError:
        if collected():return
        raise
    assert caller(['systemctl','show',unit,'-p','ActiveState','--value']).stdout.strip() in ('inactive','failed'),'persist service remains active'


def main(root):
    r=pathlib.Path(root).resolve();m=json.loads((r/'run.json').read_text());base=r/'extended';build=pathlib.Path(m['build_root']);state={'source':m['source'],'rounds':0,'failures':{},'notrun':{},'missed_rounds':0,'next_round':0,'state':'WAITING'}
    assert os.geteuid()==0
    uid=m['fixture_uid'];gid=m['fixture_gid'];extra_mount=pathlib.Path(m['identity_mount']);persistent_units=[]
    def allowed():
        try:l=json.loads((r/'client0/lease.json').read_text());return l['allow_write'] is True and l['valid_until']>time.time() and not (r/'client0/drain.request').exists()
        except (OSError,ValueError,KeyError):return False
    def mark():save(base/'state.json',state)
    def fixture_user(cmd):return ['setpriv','--reuid',str(uid),'--regid',str(gid),'--clear-groups',*map(str,cmd)]
    def stage(name,cmd,result_path,kind,receipt):
        save(base/'active-stage.json',{'stage':name,'command':list(map(str,cmd)),'result':str(result_path),'time':time.time()})
        rc=run_suite(list(map(str,cmd)),timeout=1200,allow_continue=allowed)
        assert rc in (0,1),(name,'harness exit',rc)
        if kind=='identity':
            raw=json.loads(result_path.read_text());assert raw['complete'] and len(raw['rows'])==raw['selected'];rows={x['case']:(x['result'],x['detail']) for x in raw['rows']}
        else:rows=parse_results(result_path)
        assert rows and (rc!=0 or not any(v[0]=='FAIL' for v in rows.values())),name
        receipt[name]={'rc':rc,'selected':len(rows),'counts':dict(collections.Counter(v[0] for v in rows.values())),'cases':{n:v[0] for n,v in rows.items()},'details':{n:v[1] for n,v in rows.items() if v[0]!='PASS'}}
        for n,v in rows.items():
            if v[0]=='FAIL':state['failures'][name+'/'+n]=state['failures'].get(name+'/'+n,0)+1
            elif v[0]!='PASS':state['notrun'][name+'/'+n]=state['notrun'].get(name+'/'+n,0)+1
        mark()
        return rows
    def prune_passes(mount,base_name,rows):
        assert '/' not in base_name and base_name.startswith(('posix-peer04-','posix-persist-')),base_name
        passed=[n for n,v in rows.items() if v[0]=='PASS'];assert all(pathlib.Path(n).name==n for n in passed)
        code='import json,pathlib,shutil,sys; p=pathlib.Path(sys.argv[1]); names=json.loads(sys.argv[2]); [(shutil.rmtree(p/n) if (p/n).is_dir() else None) for n in names]; p.rmdir() if p.exists() and not any(p.iterdir()) else None'
        call(fixture_user(['python3','-c',code,mount/base_name,json.dumps(passed)]))
    def mount_persist(ordinal,phase,mount):
        unit=m['unit_prefix']+'persist-%02d-%s'%(ordinal,phase)
        assert call(['systemctl','show',unit,'-p','LoadState','--value']).stdout.strip()=='not-found'
        persistent_units.append(unit);save(base/'persist-units.json',persistent_units)
        call(['systemd-run','--unit='+unit,'-p','MemoryMax=250M','-p','Restart=no','-p','KillMode=control-group','-p','StandardOutput=null','-p','StandardError=null','--setenv=EFS_TRANSPORT=tcp','python3',r/'harness/service.py',base,unit,'--continuous',build/'efs-fuse','127.0.0.1:19820',mount,'-f','-o','allow_other,nosuid,nodev'])
        save(base/'active-persist.json',{'unit':unit,'mount':str(mount),'phase':phase,'closed':False})
        end=time.monotonic()+30
        while subprocess.run(['mountpoint','-q',str(mount)]).returncode:
            if time.monotonic()>=end:raise RuntimeError('persist mount startup deadline')
            time.sleep(.2)
        call(['timeout','10','stat',mount],timeout=12)
        return unit
    def stop_persist(mount,unit):
        p=subprocess.run(['bash','scripts/client.sh','stop',str(mount)],cwd=build,capture_output=True,text=True,timeout=660)
        save(base/(unit+'-stop.json'),{'rc':p.returncode,'stdout':p.stdout,'stderr':p.stderr})
        assert p.returncode==0,'persist client clean stop failed'
        assert subprocess.run(['mountpoint','-q',str(mount)]).returncode!=0,'persist mount remains after stop'
        # The binary has exited, but service.py may still be in its existing
        # two-second poll. Complete the owned systemd stop job before remount.
        finish_owned_service(unit)
        save(base/'active-persist.json',{'unit':unit,'mount':str(mount),'closed':True})
    try:
        while not (r/'client0/drain.request').exists():
            now=time.time();ordinal=int((now-m['start'])//INTERVAL)
            if ordinal<state['next_round'] or not allowed():time.sleep(10);continue
            state['missed_rounds']+=max(0,ordinal-state['next_round']);state.update(next_round=ordinal+1,state='RUNNING',round=ordinal);mark();receipt={'round':ordinal,'time':now,'source':m['source']}
            stage('identity',['python3',r/'posix/posix_identity.py',extra_mount,r/'identity-probe','--results',base/('identity-%02d.json'%ordinal),'--tag','round%02d'%ordinal],base/('identity-%02d.json'%ordinal),'identity',receipt)
            peer_result=base/('peer-%02d.tsv'%ordinal)
            peer_rows=stage('peer',fixture_user(['python3',r/'posix/posix_2client.py','--local',r/'client0/mount-a',r/'client0/mount-b','--parent','posix-peer04-r%02d'%ordinal,'--results',peer_result,'--keep']),peer_result,'tsv',receipt)
            prune_passes(r/'client0/mount-a','posix-peer04-r%02d'%ordinal,peer_rows)
            pm=pathlib.Path(m['mount_prefix']+'persist-%02d'%ordinal);pm.mkdir();unit=mount_persist(ordinal,'prepare',pm)
            result=base/('persist-prepare-%02d.tsv'%ordinal)
            prepared_rows=stage('persist_prepare',fixture_user(['python3',r/'posix/posix_persist.py',pm,'--phase','prepare','--tag','run04-r%02d'%ordinal,'--results',result,'--keep']),result,'tsv',receipt)
            stop_persist(pm,unit);unit=mount_persist(ordinal,'verify',pm)
            result=base/('persist-verify-%02d.tsv'%ordinal)
            verified_rows=stage('persist_verify',fixture_user(['python3',r/'posix/posix_persist.py',pm,'--phase','verify','--tag','run04-r%02d'%ordinal,'--results',result,'--keep']),result,'tsv',receipt)
            keep_rows={n:v if prepared_rows[n][0]=='PASS' else ('FAIL','prepare failed') for n,v in verified_rows.items()}
            host=call(['hostname','-s']).stdout.strip();prune_passes(pm,'posix-persist-'+host+'-run04-r%02d'%ordinal,keep_rows)
            stop_persist(pm,unit);pm.rmdir()
            state.update(rounds=state['rounds']+1,state='WAITING',last_receipt=receipt);save(base/('round-%02d.json'%ordinal),receipt);mark()
        state['state']='DRAINED';mark();return 0
    except BaseException as e:
        import traceback
        state.update(state='HALTED',error=type(e).__name__+': '+str(e),traceback=traceback.format_exc());mark();return 1
if __name__=='__main__':raise SystemExit(main(sys.argv[1]))
