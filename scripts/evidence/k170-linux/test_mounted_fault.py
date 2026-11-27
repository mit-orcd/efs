#!/usr/bin/env python3
"""Local-only oracle/state-machine controls. No daemon, mount, socket or remote run."""
import ast, re, argparse, importlib.util, json, pathlib, subprocess, sys, tempfile, types, unittest
from unittest.mock import patch
P=pathlib.Path(__file__).with_name('mounted_fault.py')
spec=importlib.util.spec_from_file_location('fault_controller',P);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def row(i,n,accepted=None,error=None,ino=None):
    wanted=n*m.BLOCK;accepted=wanted if accepted is None else accepted;calls=[];off=0
    while off<accepted:
        size=min(m.BLOCK,accepted-off);calls.append(dict(offset=off,requested=m.BLOCK,returned=size,errno=None,start=1.,end=2.));off+=size
    problem=None
    if error is not None:
        calls.append(dict(offset=off,requested=m.BLOCK-(off%m.BLOCK),returned=None,errno=error,start=2.,end=33.))
        problem=dict(stage='write',errno=error,error='injected local oracle input')
    return dict(writer=i,ino=ino or i+100,accepted=accepted,requested=wanted,error=problem,calls=calls,finished=34.)

def write_file(root,r):
    with (root/f"file-{r['writer']}").open('xb') as f:
        left=r['accepted'];b=0
        while left:
            n=min(left,m.BLOCK);f.write(m.block(r['writer'],b)[:n]);left-=n;b+=1

class OracleTests(unittest.TestCase):
    def test_timestamped_parsers_and_strict_budget(self):
        # Load only pure parser helpers from the normal launcher: importing the
        # whole launcher would parse argv and start a Cell.
        source=ast.parse(P.with_name('mounted.py').read_text())
        pure=ast.Module(body=[n for n in source.body if isinstance(n,ast.FunctionDef) and n.name in ('normalize_log','valid_budgets')],type_ignores=[])
        normal={'re':re};exec(compile(pure,'mounted-parser-helpers','exec'),normal)
        budget='buf-budget hard=268435456 drain=67108864 slab=33554432'
        lines=[budget,'buf-fault drain held=12 live=1 reserved=0 backing=1 limit=1',
               'dcache-pressure failed=body','buf-fault drain released=12',
               f'write-admission-fail ino=100 rc=-{m.errno.EAGAIN} now_ms=30001 deadline_ms=30000']
        raw='\n'.join(lines)
        stamped='\n'.join('2026-11-25T23:37:01.466Z '+line for line in lines)
        self.assertEqual(m.log_evidence(stamped),m.log_evidence(raw))
        e=m.log_evidence(stamped);m.validate_hook(e,True)
        self.assertEqual(e['expired'],[dict(ino=100,now_ms=30001,deadline_ms=30000)])
        for normalize,validate in ((m.normalize_log,m.valid_budgets),(normal['normalize_log'],normal['valid_budgets'])):
            self.assertEqual(normalize(stamped),raw)
            self.assertTrue(validate([budget,budget]))
            for records in ([],[budget.replace('268435456','268435455')],
                            [budget.replace('67108864','67108863')],
                            [budget.replace('33554432','8388608')],
                            [budget,budget+' extra'],['buf-budget hard=bad drain=67108864 slab=33554432']):
                self.assertFalse(validate(records),records)
                with self.assertRaises(m.Incomplete):m.validate_hook(dict(e,budgets=records),True)
            for prefix in ('garbage ','2026-11-25T23:37:01Z ','2026-11-25T23:37:01.466+00:00 ',
                           '2026-99-25T23:37:01.466Z ',' 2026-11-25T23:37:01.466Z ',
                           '2026-11-25T23:37:01.466Z  '):
                invalid='\n'.join(prefix+line for line in lines)
                parsed=m.log_evidence(invalid)
                self.assertEqual(parsed,dict(held=[],released=[],pressure_events=0,expired=[],budgets=[]))
                self.assertFalse(validate([normalize(prefix+budget)]))

    def test_release_must_be_observed_before_deadline(self):
        evidence={'expired':[]}
        m.validate_release_timing(100,124.99,evidence,'')
        for observed in (99,125,130):
            with self.assertRaises(m.Incomplete):m.validate_release_timing(100,observed,evidence,'')
        with self.assertRaises(m.Incomplete):m.validate_release_timing(100,101,{'expired':[{'ino':1}]},'')
        with self.assertRaises(m.Incomplete):m.validate_release_timing(100,101,evidence,'2026-11-25T23:45:22.224Z write-pressure-exhausted waits=1')
        with self.assertRaises(RuntimeError):m.run_case(argparse.Namespace(case='release',writers=32))

    def test_expired_operation_does_not_run(self):
        with self.assertRaises(m.LimitExpired):
            m.bounded(m.time.monotonic()-1,1,lambda:self.fail('expired operation ran'))

    def test_strict_oracles(self):
        evidence=m.log_evidence(f'buf-budget hard=268435456 drain=67108864 slab=33554432\nbuf-fault drain held=12 live=1 reserved=0 backing=1 limit=1\ndcache-pressure failed=body\nbuf-fault drain released=12\nwrite-admission-fail ino=100 rc=-{m.errno.EAGAIN} now_ms=30001 deadline_ms=30000\n')
        m.validate_hook(evidence,True)
        rows=[row(0,2,m.BLOCK+17,m.errno.EAGAIN),row(1,2)]
        self.assertEqual(m.validate_write_rows(rows,2,2,'deadline',evidence),[100])
        with self.assertRaises(RuntimeError):m.validate_write_rows(rows,2,2,'release',evidence)
        bad=[row(0,2,0,m.errno.ENOMEM),row(1,2)]
        with self.assertRaises(RuntimeError):m.validate_write_rows(bad,2,2,'deadline',evidence)
        with self.assertRaises(m.Incomplete):m.validate_write_rows([row(0,2),row(1,2)],2,2,'deadline',evidence)
        with self.assertRaises(m.Incomplete):m.validate_write_rows([row(0,2,0,m.errno.EAGAIN),row(1,2)],2,2,'deadline',evidence)
        for change in ({'held':[]},{'held':[0]},{'released':[11]},{'pressure_events':0},{'budgets':[]}):
            with self.assertRaises(m.Incomplete):m.validate_hook(dict(evidence,**change),True)
        with self.assertRaises(m.Incomplete):m.validate_write_rows(rows,2,2,'deadline',dict(evidence,expired=[]))
        rows[0]['accepted']+=1
        with self.assertRaises(RuntimeError):m.validate_write_rows(rows,2,2,'deadline',evidence)

    def test_actual_local_worker_and_prefix_verifier(self):
        with tempfile.TemporaryDirectory() as d:
            r=pathlib.Path(d);root=r/'files';out=r/'out';root.mkdir();out.mkdir()
            base=[sys.executable,str(P),'_worker','--root',str(root),'--out',str(out),'--tag','local','--writers','2','--blocks','2']
            proc=subprocess.Popen(base+['--mode','writes','--worker-seconds','10'])
            try:
                rows=m.wait_for(lambda:m.write_rows_ready(out,2),m.time.monotonic()+5,'local writes')
                self.assertFalse((out/'recovery-0.json').exists())
                m.validate_write_rows(rows,2,2,'release',{})
                m.save(out/'resume.json',{'tag':'local','marker_removed':True})
                self.assertEqual(proc.wait(timeout=5),0)
            finally:
                if proc.poll() is None:proc.kill();proc.wait()
            subprocess.run(base+['--mode','trigger'],check=True)
            subprocess.run(base+['--mode','verify'],check=True)
            # Independent prefix view: one EAGAIN writer, one complete writer.
            out2=r/'prefix';out2.mkdir()
            partial=row(0,2,m.BLOCK+17,m.errno.EAGAIN,rows[0]['ino'])
            with (root/'file-0').open('r+b') as f:f.truncate(partial['accepted'])
            m.save(out2/'write-0.json',partial);m.save(out2/'write-1.json',rows[1])
            cmd=[sys.executable,str(P),'_worker','--root',str(root),'--out',str(out2),'--tag','local','--writers','2','--blocks','2','--mode','verify']
            subprocess.run(cmd,check=True)
            with (root/'file-0').open('ab') as f:f.write(b'X')
            bad=subprocess.run(cmd,capture_output=True,text=True)
            self.assertNotEqual(bad.returncode,0);self.assertIn('size differs',bad.stderr)
            with (root/'file-0').open('r+b') as f:f.truncate(partial['accepted']);f.seek(3);f.write(b'X')
            bad=subprocess.run(cmd,capture_output=True,text=True)
            self.assertNotEqual(bad.returncode,0);self.assertIn('prefix corrupt',bad.stderr)

    def fake_case(self,case,missing_hook=False,unmount_raises=False):
        with tempfile.TemporaryDirectory() as d:
            r=pathlib.Path(d);tree=r/'tree';(tree/'scripts/evidence/ior').mkdir(parents=True)
            for name in m.BINARIES:(tree/name).write_text('fake '+name)
            fake='''
from pathlib import Path
import os
class Proc:
 def __init__(self,i):self.pid=i;self.returncode=None
 def poll(self):return self.returncode
class Cell:
 def __init__(self,a,n,d):
  self.work=Path(a.work)/d.name;self.mnts=[self.work/'mnt0'];self.env=dict(os.environ);self.procs=[];self.pumps=[];self.cleanup_errors=[]
 def start(self):
  self.work.mkdir(parents=True);self.procs=[Proc(i) for i in range(3)]
 def mount(self):self.mnts[0].mkdir(exist_ok=True)
 def unmount(self):
  if 'broken' in str(self.work):raise RuntimeError('injected unmount failure')
  return 0
 def stop(self):raise AssertionError('controller must stop each member independently')
def group_present(p):return p.returncode is None
def terminate_owned(p,**kwargs):p.returncode=0;return []
'''
            (tree/'scripts/evidence/ior/ior_scaling.py').write_text(fake)
            manifest=r/'manifest.json';manifest.write_text(json.dumps({'source_id':'a'*40,'efs_faults':1,'binaries':{n:m.digest(tree/n) for n in m.BINARIES}}))
            a=argparse.Namespace(root=str(r/'work'),out=str(r/'out'),tree=str(tree),tag='broken' if unmount_raises else 'fake',source_id='a'*40,fault_manifest=str(manifest),port=19920,case_seconds=1200,writers=2,blocks=2,case=case)
            events=[]
            class Job:
                def __init__(self,name):self.name=name;self.returncode=None
                def poll(self):return self.returncode
            class FakeJobs:
                def __init__(self,h,out,env):self.out=out;self.env=env;self.h=h;self.pending=None;self.root=None
                def start(self,name,argv):
                    events.append('start:'+name)
                    # robustly extract only the needed option (argv has an action word).
                    self.root=pathlib.Path(argv[argv.index('--root')+1]);log=self.root.parent.parent/'efs-fuse-mnt0.log'
                    proc=Job(name)
                    if name=='writers':
                        rows=[row(0,2,m.BLOCK+17,m.errno.EAGAIN) if case=='deadline' else row(0,2),row(1,2)]
                        for rr in rows:write_file(self.root,rr)
                        m.save(self.out/'write-1.json',rows[1])
                        if case=='deadline':m.save(self.out/'write-0.json',rows[0])
                        else:self.pending=rows[0]
                        log.write_text('buf-budget hard=268435456 drain=67108864 slab=33554432\n'+('' if missing_hook else 'buf-fault drain held=12 live=1 reserved=0 backing=1 limit=1\ndcache-pressure failed=body\n')+(f'write-admission-fail ino=100 rc=-{m.errno.EAGAIN} now_ms=30001 deadline_ms=30000\n' if case=='deadline' else ''))
                    elif 'trigger' in name:
                        self.root.joinpath('control.bin').write_bytes(m.control_bytes(a.tag))
                        m.save(self.out/'trigger.json',{'accepted':32,'fsync':True,'closed':True})
                        with log.open('a') as f:f.write('buf-fault drain released=12\n')
                        if self.pending:m.save(self.out/'write-0.json',self.pending);self.pending=None
                        proc.returncode=0
                    elif name=='verify':
                        self.assert_resume()
                        m.worker(argparse.Namespace(mode='verify',root=str(self.root),out=str(self.out),writers=2,blocks=2,tag=a.tag));proc.returncode=0
                    return proc
                def assert_resume(self):
                    assert m.read_json(self.out/'resume.json')=={'tag':a.tag,'marker_removed':True}
                    assert not pathlib.Path(self.env['EFS_FAULT_DRAIN_FILE']).exists()
                def finish(self,proc,end,seconds):
                    events.append('finish:'+proc.name)
                    if proc.name=='writers':
                        self.assert_resume()
                        for rr in m.load_rows(self.out,2,'write'):m.save(self.out/f"recovery-{rr['writer']}.json",dict(writer=rr['writer'],accepted=rr['accepted'],fsync=True,closed=True,error=None))
                        proc.returncode=0
                    assert proc.returncode==0
                def cleanup(self,end):events.append('job-cleanup');return []
            class Socket:
                def __enter__(self):return self
                def __exit__(self,*args):pass
                def bind(self,*args):pass
            def immediate(fn,end,what):
                value=fn()
                if value is None:raise m.Incomplete(what)
                return value
            with patch.object(m,'Jobs',FakeJobs),patch.object(m.socket,'socket',Socket),patch.object(m,'bounded',lambda end,seconds,fn:fn()),patch.object(m,'wait_for',immediate):
                rc=m.run_case(a)
            receipt=m.read_json(r/'out'/a.tag/'case.json')
            self.assertEqual(receipt['closure']['member_rc'],[0,0,0])
            self.assertIn('job-cleanup',events)
            if unmount_raises:self.assertEqual(rc,1)
            elif missing_hook:self.assertEqual(rc,3)
            else:
                self.assertEqual(rc,0,receipt)
                self.assertEqual(receipt['status'],'PASS');self.assertEqual(receipt['verification']['status'],'PASS')
                self.assertLess(events.index('finish:trigger'),events.index('finish:writers'))

    def test_fake_release(self):self.fake_case('release')
    def test_fake_deadline(self):self.fake_case('deadline')
    def test_hook_missing_incomplete(self):self.fake_case('release',missing_hook=True)
    def test_cleanup_exception_still_stops_members(self):self.fake_case('deadline',unmount_raises=True)

if __name__=='__main__':unittest.main()
