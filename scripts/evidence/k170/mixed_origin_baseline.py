#!/usr/bin/env python3
"""Retain the pre-fix counterexample on immutable owner+portable-test source.
No product edits or live cluster. Only the fixture interleaving is injected.
"""
from pathlib import Path
import argparse
import os
import subprocess
import sys
import shutil
import tempfile
root=Path(__file__).resolve().parents[3]
parser=argparse.ArgumentParser()
parser.add_argument('--base',default='980fa48d5343306ca8f67858a5a4d9e6a3664df2')
parser.add_argument('--other-drain',action='store_true')
parser.add_argument('--base-tree',type=Path,help='immutable git-archive export of --base; caller records archive hash')
parser.add_argument('--controls',action='store_true',help='run all pinned owner modes, retaining assertion failures')
args=parser.parse_args()
base=args.base
with tempfile.TemporaryDirectory(prefix='efs-k170-origin-before-') as d:
    if args.base_tree:
        for part in ('src','include','tests'):
            shutil.copytree(args.base_tree.resolve()/part,Path(d)/part)
        print('EXPORTED BASELINE',base,'source=',args.base_tree.resolve(),flush=True)
    else:
        archive=subprocess.check_output(['git','archive',base,'src','include','tests'],cwd=root)
        subprocess.run(['tar','-x','-C',d],input=archive,check=True)
    test=Path(d)/'tests/test_k170_drain_scratch.py'
    source=test.read_text()
    if 'static pthread_barrier_t go;' in source:
        # Fixture-only portability for the owner's Linux test; production is untouched.
        source=source.replace('static pthread_barrier_t go;', """static pthread_mutex_t start_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t start_cv=PTHREAD_COND_INITIALIZER;
static unsigned start_left;
static void start_gate(void){
 assert(!pthread_mutex_lock(&start_mu));assert(start_left);
 if(!--start_left)assert(!pthread_cond_broadcast(&start_cv));
 else while(start_left)assert(!pthread_cond_wait(&start_cv,&start_mu));
 assert(!pthread_mutex_unlock(&start_mu));
}""")
        source=source.replace('pthread_barrier_wait(&go);','start_gate();')
        source=source.replace('assert(!pthread_barrier_init(&go,NULL,(unsigned)n));','start_left=(unsigned)n;')
    if sys.platform == 'darwin':
        source=source.replace(", '-Wno-tsan'", '')
    test.write_text(source)
    if args.controls:
        bad=0
        for mode in __import__('re').search(r"modes = os.environ.get\('K170_MODES', '([^']+)'\)", source).group(1).split():
            r=subprocess.run([sys.executable,str(test)],env=dict(os.environ,K170_MODES=mode),capture_output=True,text=True,timeout=60)
            print(r.stdout,r.stderr,end='');print('OWNER CONTROL',mode,'PASS' if r.returncode==0 else 'FAIL',flush=True)
            bad+=r.returncode!=0
        print('OWNER CONTROL FAILURES',bad);sys.exit(bool(bad))
    env=dict(os.environ,K170_MODES='malloc',K170_BUDGET_MS='200')
    r=subprocess.run([sys.executable,str(test)],env=env,capture_output=True,text=True,timeout=30)
    print(r.stdout,r.stderr,end='');assert r.returncode==0,'isolated true malloc control must PASS'
    original=test.read_text();needle='int efs_dcache_flush_pressure_ino(efs_ino_t ino){'
    assert original.count(needle)==1
    changed=original.replace(needle,'''static void *unrelated_refusal(void *p){
 (void)p; assert(!efs_buf_alloc(1u<<30)); return NULL;
}
int efs_dcache_flush_pressure_ino(efs_ino_t ino){
 if(fail_malloc){pthread_t other;assert(!pthread_create(&other,NULL,unrelated_refusal,NULL));assert(!pthread_join(other,NULL));}
''',1)
    if args.other_drain:
        changed=changed.replace('(void)p; assert(!efs_buf_alloc(1u<<30)); return NULL;', '(void)p; efs_buf_drain_enter(); assert(!efs_buf_alloc(1u<<30)); efs_buf_drain_leave(); return NULL;')
    test.write_text(changed)
    r=subprocess.run([sys.executable,str(test)],env=env,capture_output=True,text=True,timeout=30)
    print(r.stdout,r.stderr,end='')
    assert r.returncode!=0 and 'Assertion' in r.stderr and 'results[0]==-ENOMEM' in r.stderr,'expected errno assertion, never a build error or timeout'
    print('BASELINE',base,'other_drain=',args.other_drain,': isolated malloc PASS; concurrent refusal masks true malloc, FAIL expected assertion')
