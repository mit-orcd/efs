#!/usr/bin/env python3
"""Native distributed causal controls and private production source hook checks."""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import shlex
import subprocess
import tempfile
import time
import unittest
from sanitize_env import cflags

ROOT=Path(__file__).resolve().parents[1]
HERE=ROOT/'scripts/evidence/stage3/gh'

def module(name):
    spec=importlib.util.spec_from_file_location(name,HERE/(name+'.py'))
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

h=module('correlate');hooks=module('h_hooks')

@unittest.skipUnless(platform.system()=='Linux','H schema 2 requires Linux SO_COOKIE socket lifetime identity')
class Correlation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(prefix='efs-h-correlation-');cls.addClassCleanup(cls.tmp.cleanup)
        d=Path(cls.tmp.name);cls.directory=d
        files=[HERE/n for n in ('correlate.h','correlate.c','native_control.c','correlate.py','h_hooks.py','prepare.py')]+[Path(__file__)]+[ROOT/p for p in hooks.PATHS]
        hashes={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
        cls.source=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()
        cls.session='native-h-control'
        (d/'stage3_h.h').write_bytes((HERE/'correlate.h').read_bytes())
        (d/'stage3_h_config.h').write_text('#define GH_OUTPUT '+json.dumps(str(d/'capture'))+'\n#define GH_SESSION "'+cls.session+'"\n#define GH_SOURCE "'+cls.source+'"\n')
        command=shlex.split(os.environ.get('CC','cc'))+['-std=c99','-D_GNU_SOURCE','-DGHH_CAPACITY=512','-Wall','-Wextra','-Werror','-pthread','-I'+str(d),'-I'+str(ROOT/'deps/blake3'),'-DBLAKE3_USE_NEON=0','-DBLAKE3_NO_SSE2','-DBLAKE3_NO_SSE41','-DBLAKE3_NO_AVX2','-DBLAKE3_NO_AVX512']
        command+=shlex.split(os.environ.get('EFS_TEST_CFLAGS','-O1 -g'))+cflags()
        command+=[str(HERE/'correlate.c'),str(HERE/'native_control.c')]+[str(ROOT/'deps/blake3'/n) for n in ('blake3.c','blake3_dispatch.c','blake3_portable.c')]+['-o',str(d/'probe')]
        result=subprocess.run(command,capture_output=True,timeout=60)
        if result.returncode:raise AssertionError(result.stderr.decode())
        with (d/'server.log').open('wb') as log:
            server=subprocess.Popen([str(d/'probe'),'server',str(d/'port')],stdout=log,stderr=log)
            try:
                deadline=time.monotonic()+5
                while not (d/'port').exists() and server.poll() is None and time.monotonic()<deadline:time.sleep(.01)
                if not (d/'port').exists():raise AssertionError((d/'server.log').read_text())
                port=(d/'port').read_text().strip()
                subprocess.run([str(d/'probe'),'client',port],capture_output=True,check=True,timeout=10)
                if server.wait(timeout=10):raise AssertionError((d/'server.log').read_text())
            finally:
                if server.poll() is None:server.kill();server.wait()
        cls.raw=[p.read_bytes() for p in sorted(d.glob('capture.h.*.jsonl'))]
        cls.rows=[[json.loads(line) for line in raw.splitlines()] for raw in cls.raw]
        cls.roster=[[r[0]['host'],r[0]['pid']] for r in cls.rows]
        cls.result=h.summarize(cls.raw,cls.session,cls.source,cls.roster,[(1,1,7),(1,2,7)])
        assert hashes=={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
        if os.environ.get('GH_H_EVIDENCE'):
            out=Path(os.environ['GH_H_EVIDENCE']);out.mkdir(parents=True,exist_ok=False)
            meta=dict(source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
                      source_dirty=bool(subprocess.check_output(['git','status','--porcelain'],cwd=ROOT)),sources=hashes,
                      binary_sha256=hashlib.sha256((d/'probe').read_bytes()).hexdigest(),command=command,environment=platform.platform(),
                      config_sha256=hashlib.sha256((d/'stage3_h_config.h').read_bytes()).hexdigest(),
                      compiler=subprocess.check_output(shlex.split(os.environ.get('CC','cc'))+['--version'],text=True),
                      source_binding=cls.source,session=cls.session,participants=cls.roster,expected_files=[(1,1,7),(1,2,7)])
            (out/'metadata.json').write_text(json.dumps(meta,indent=2)+'\n')
            for i,raw in enumerate(cls.raw):(out/('capture-'+str(i)+'.jsonl')).write_bytes(raw)
            (out/'result.json').write_text(json.dumps(cls.result,indent=2)+'\n')

    def reduce(self,rows):
        return h.summarize([('\n'.join(json.dumps(r) for r in stream)+'\n').encode() for stream in rows],self.session,self.source,self.roster,[(1,1,7),(1,2,7)])

    def test_full_file_rounds_and_actual_job_wait(self):
        self.assertEqual(self.result['unique_committed_entries'],11)
        self.assertEqual(self.result['index_only_completions'],1)
        self.assertEqual(self.result['unassigned_committed_entries'],1)
        self.assertEqual(len(self.result['files']),2)
        for f in self.result['files']:
            self.assertTrue(f['lifecycle_complete'])
            self.assertEqual((f['committed_rounds'],f['writer_blocked_rounds']),(5,3))
            self.assertIn('job',[w['kind'] for w in f['writer_wait_calls']])
            self.assertEqual(f['committed_entry_tags']['91'],1)
            self.assertNotIn('77',f['committed_entry_tags'])
        self.assertTrue(all(v=='NOTRUN' for v in self.result['live_gates'].values()))

    def test_stream_ordinals_and_scoped_wait_budget(self):
        sends=[r for rows in self.rows for r in rows if r.get('kind')==6]
        self.assertEqual(sorted(r['x'][2] for r in sends),list(range(1,15)))
        self.assertEqual(len({r['hash'] for r in sends}),14)
        # Native fixture sends each identical PUT body twice on one connection.
        self.assertEqual(len(sends),14)
        for mode in ('idlewait','overlap'):
            before=set(self.directory.glob('capture.h.*.jsonl'))
            subprocess.run([str(self.directory/'probe'),mode,'0'],check=True,timeout=10)
            raw=next(iter(set(self.directory.glob('capture.h.*.jsonl'))-before)).read_bytes()
            if mode=='idlewait':self.assertEqual(h.parse(raw,self.session,self.source)[1],{})
            else:
                with self.assertRaises(ValueError):h.parse(raw,self.session,self.source)
        rows=copy.deepcopy(self.rows)
        next(r for stream in rows for r in stream if r.get('kind')==6)['x'][2]+=1
        with self.assertRaises(ValueError):self.reduce(rows)

    def test_reply_wait_uses_socket_not_thread_last_send(self):
        before=set(self.directory.glob('capture.h.*.jsonl'))
        subprocess.run([str(self.directory/'probe'),'multisocket','0'],check=True,timeout=10)
        raw=next(iter(set(self.directory.glob('capture.h.*.jsonl'))-before)).read_bytes()
        _,events=h.parse(raw,self.session,self.source)
        sends=[r['seq'] for r in events.values() if r['kind']==6]
        waits=[r['x'][1] for r in events.values() if r['kind']==8]
        self.assertEqual(waits,sends)
        self.assertEqual(len(waits),2)

    def test_background_publisher_requires_explicit_wait_owner(self):
        self.assertTrue(any(w['kind']=='publication' for f in self.result['files'] for w in f['writer_wait_calls']))
        rows=copy.deepcopy(self.rows)
        for stream in rows:
            scopes={r['seq']:r for r in stream if r.get('kind')==1}
            dep=next((r for r in stream if r.get('kind')==11 and scopes[r['ref']]['x'][0]==7),None)
            if dep:
                # Preserve event framing, but make the edge point to an unrelated
                # earlier ADMIT. A publication wait must reject the missing owner.
                dep['ref']=next(k for k,v in scopes.items() if v['x'][0]==5)
                break
        with self.assertRaises(ValueError):self.reduce(rows)

    def test_aggregate_budget_boundary_and_index_only_refusal(self):
        rows=copy.deepcopy(self.rows)
        stream=next(s for s in rows if any(r.get('kind')==5 for r in s))
        prototype=copy.deepcopy(next(r for r in stream if r.get('kind')==5 and r['x'][1]==900))
        stream[0]['capacity']=65536
        extra=h.MAX_EVENTS-sum(len(s)-2 for s in rows)
        terminal=stream.pop();last_ns=max(r.get('ns',0) for r in stream)
        for i in range(extra):
            row=copy.deepcopy(prototype);row.update(seq=len(stream),thread=9999,ns=last_ns+i+1)
            stream.append(row)
        terminal['events']=len(stream)-1;stream.append(terminal)
        out=self.reduce(rows)
        self.assertEqual([f['committed_rounds'] for f in out['files']],[5,5])
        row=copy.deepcopy(stream[-2]);row['seq']+=1;row['ns']+=1
        stream.insert(-1,row);stream[-1]['events']+=1
        with self.assertRaisesRegex(ValueError,'event bound'):self.reduce(rows)
        with self.assertRaisesRegex(ValueError,'aggregate input bound'):
            h.summarize([b'x'*(h.MAX_INPUT_BYTES+1)],self.session,self.source,self.roster,[(1,1,7),(1,2,7)])
        rows=copy.deepcopy(self.rows)
        proposal=next(r for stream in rows for r in stream if r.get('kind')==4 and r['ref'] and r['x'][0]==1)
        proposal['kind']=12;proposal['x'][2]=0
        out=self.reduce(rows)
        self.assertEqual(sum(f['lifecycle_complete'] for f in out['files']),1)
        self.assertEqual(out['unresolved_index_only_completions'],2)

    def test_native_job_failure_is_preserved(self):
        before=set(self.directory.glob('capture.h.*.jsonl'))
        subprocess.run([str(self.directory/'probe'),'joberror','0'],check=True,timeout=10)
        raw=next(iter(set(self.directory.glob('capture.h.*.jsonl'))-before)).read_bytes()
        _,events=h.parse(raw,self.session,self.source)
        end=next(r for r in events.values() if r['kind']==2)
        self.assertEqual(end['x'][0],(1<<64)-5)

    def test_native_overflow_and_ambiguous_rpc(self):
        before=set(self.directory.glob('capture.h.*.jsonl'))
        subprocess.run([str(self.directory/'probe'),'overflow','0'],check=True,timeout=10)
        raw=next(iter(set(self.directory.glob('capture.h.*.jsonl'))-before)).read_bytes()
        with self.assertRaises(ValueError):h.parse(raw,self.session,self.source)
        rows=copy.deepcopy(self.rows)
        sends=[r for stream in rows for r in stream if r.get('kind')==6]
        sends[1]['hash']=sends[0]['hash']
        with self.assertRaises(ValueError):self.reduce(rows)

    def test_every_record_removed_fails_closed(self):
        for s,stream in enumerate(self.rows):
            for i in range(len(stream)):
                rows=copy.deepcopy(self.rows);del rows[s][i]
                with self.subTest(stream=s,index=i),self.assertRaises(ValueError):self.reduce(rows)

    def test_roster_source_loss_truncation(self):
        with self.assertRaises(ValueError):h.summarize(self.raw[:1],self.session,self.source,self.roster,[(1,1,7),(1,2,7)])
        with self.assertRaises(ValueError):h.summarize(self.raw,self.session,'b'*64,self.roster,[(1,1,7),(1,2,7)])
        for key in ('lost','incomplete','events'):
            rows=copy.deepcopy(self.rows);rows[0][-1][key]+=1
            with self.assertRaises(ValueError):self.reduce(rows)
        with self.assertRaises(ValueError):h.summarize([self.raw[0][:-1],self.raw[1]],self.session,self.source,self.roster,[(1,1,7),(1,2,7)])

    def test_identity_conflicts_and_unmatched_wait(self):
        for kind,field in [(5,2),(4,2),(8,1)]:
            rows=copy.deepcopy(self.rows)
            r=next(r for stream in rows for r in stream if r.get('kind')==kind)
            r['x'][field]+=100000
            with self.subTest(kind=kind),self.assertRaises(ValueError):self.reduce(rows)

    def test_shared_batch_commit_is_counted_once_globally(self):
        rows=copy.deepcopy(self.rows)
        for stream in rows:
            for r in stream:
                if r.get('kind') in (4,5) and r['x'][:2]==[1,25]:r['x'][1]=15
        out=self.reduce(rows)
        self.assertEqual(out['unique_committed_entries'],10)
        self.assertEqual([f['committed_rounds'] for f in out['files']],[5,5])
        self.assertEqual([f['writer_blocked_rounds'] for f in out['files']],[3,3])

    def test_missing_completion_edge_is_not_a_zero_wait_claim(self):
        rows=copy.deepcopy(self.rows)
        stream=next(s for s in rows if any(r.get('kind')==11 for r in s))
        removed=next(r['seq'] for r in stream if r.get('kind')==11)
        stream[:]=[r for r in stream if r.get('seq')!=removed]
        for r in stream[1:-1]:
            if r['seq']>removed:r['seq']-=1
            if r['ref']>removed:r['ref']-=1
            if r['kind']==8 and r['x'][1]>removed:r['x'][1]-=1
            if r['kind']==11 and r['x'][0]>removed:r['x'][0]-=1
        stream[-1]['events']-=1
        with self.assertRaisesRegex(ValueError,'without writer dependency'):self.reduce(rows)

    def test_partial_settle_does_not_complete_file(self):
        rows=copy.deepcopy(self.rows)
        r=next(r for stream in rows for r in stream if r.get('kind')==10 and r['x'][0]==8)
        r['x'][1]=0
        out=self.reduce(rows)
        self.assertEqual(sum(f['lifecycle_complete'] for f in out['files']),1)

    def test_all_generated_wrapper_signatures_compile(self):
        changed=hooks.instrument({p:(ROOT/p).read_text() for p in hooks.PATHS})
        code='\n'.join(['#include "client_internal.h"','#include "efs/put_ticket.h"','#include "stage3_h.h"',
                         'typedef uint64_t fuse_ino_t;','struct fuse_file_info; struct fuse_bufvec; struct efs_raft_host;',
                         'efs_ino_t efs_file_ino(struct fuse_file_info *, efs_ino_t);',
                         'struct parked_put;', 'struct chunk_put_job { uint64_t ghh_origin; };'])+'\n'
        for path,text in changed.items():
            for name in sorted(set(re.findall(r'\bghh_impl_(\w+)\(',text))):
                a,b,c=hooks.function(text,name)
                signature=text[a:b]
                impl=signature.replace(name+'(', 'ghh_impl_'+name+'(',1)
                code+=impl+'{return 0;}\n'+text[a:c]+'\n'
        src=self.directory/'wrappers.c';src.write_text(code)
        command=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-fsyntax-only','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-Wno-unused-function',
                   '-I'+str(self.directory),'-I'+str(ROOT/'include'),'-I'+str(ROOT/'src/client')]
        result=subprocess.run(command+[str(src)],capture_output=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr.decode())

    def test_real_instrumented_ticket_owner(self):
        changed=hooks.instrument({p:(ROOT/p).read_text() for p in hooks.PATHS})
        d=self.directory/'owner';d.mkdir()
        (d/'stage3_h.h').write_bytes((HERE/'correlate.h').read_bytes())
        (d/'stage3_h_config.h').write_text('#define GH_OUTPUT '+json.dumps(str(d/'capture'))+'\n#define GH_SESSION "owner-control"\n#define GH_SOURCE "'+self.source+'"\n')
        (d/'runtime.c').write_bytes((HERE/'correlate.c').read_bytes())
        (d/'owner.c').write_text(changed['src/client/put_ticket_owner.c']+'\n#include "runtime.c"\n')
        env=dict(os.environ,EFS_PUT_OWNER_SOURCE=str(d/'owner.c'))
        if 'sanitize=address' in env.get('EFS_TEST_CFLAGS',''):env['EFS_TEST_SANITIZE']='1'
        runner = """import hashlib,json,os,runpy,subprocess,sys
from pathlib import Path
real=subprocess.run
records=[]
def run(*args,**kwargs):
    result=real(*args,**kwargs)
    cmd=args[0]
    if isinstance(cmd,list) and '-o' in cmd:
        binary=Path(cmd[cmd.index('-o')+1])
        records.append(dict(command=cmd,binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest()))
    return result
subprocess.run=run
sys.path.insert(0,sys.argv[1])
runpy.run_path(sys.argv[2],run_name='__main__')
if os.environ.get('GH_H_EVIDENCE'):
    (Path(os.environ['GH_H_EVIDENCE'])/'owner-build.json').write_text(json.dumps(records,indent=2)+'\\n')
"""
        result=subprocess.run([os.environ.get('PYTHON','python3'),'-c',runner,str(ROOT/'tests'),str(ROOT/'tests/test_put_ticket_owner.py')],env=env,capture_output=True,timeout=25)
        if os.environ.get('GH_H_EVIDENCE'):
            (Path(os.environ['GH_H_EVIDENCE'])/'owner-stdout.txt').write_bytes(result.stdout)
            (Path(os.environ['GH_H_EVIDENCE'])/'owner-stderr.txt').write_bytes(result.stderr)
        self.assertEqual(result.returncode,0,result.stderr.decode()+result.stdout.decode())

    def test_production_hook_coverage_and_double_application(self):
        original={p:(ROOT/p).read_text() for p in hooks.PATHS}
        changed=hooks.instrument(original)
        self.assertEqual(len(changed),10)
        with self.assertRaises(ValueError):hooks.instrument(changed)
        self.assertIn('ghh_origin',changed['src/client/efs_fuse/writeback.c'])
        self.assertIn('ghh_dependency(take[i]->ghh_origin)',changed['src/client/put_ticket_owner.c'])
        self.assertIn('ghh_outcome(ghh_ids[ghh_i]',changed['src/client/inode_rpc.c'])
        self.assertIn('ghh_receive(conn->fd',changed['src/server/handler.c'])
        self.assertIn('ghh_entry(5, g->group, index, term',changed['src/server/raft_host.c'])

if __name__=='__main__':unittest.main()
