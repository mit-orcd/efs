#!/usr/bin/env python3
"""K625: the give-back keeps a chunk's bytes below the lost one and drops the old identity after the slot lock. A
background PUT that starts and completes in between records a new identity, which the by-chunk drops then forget.

Sliced: report_drop_rest() and report_drop_chunk() from the K201 unit. The PUT is modelled by its locking (every PUT of
a dirty entry takes the slot's io lock, then its mutex) and runs at the first of the drops; where the io lock is held it
runs after report_drop_rest() returns. Required: its identity is still recorded at the end."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[1]
k201 = (root / 'tests/test_k201_ordered_size.py').read_text()
ns = {'__file__': str(root / 'tests/test_k201_ordered_size.py')}
exec(k201.split('with tempfile.TemporaryDirectory')[0], ns)
code = ns['code']


def sub(old, new):
    global code
    assert old in code, old  # the fixture is another test's: a stub that moved must fail here
    code = code.replace(old, new)


sub('static const efs_ino_t t_give_back_drop;', 'static efs_ino_t t_give_back_drop;')
sub('static void putid_drop(efs_ino_t i,uint32_t ci,uint64_t gen){(void)i;(void)ci;(void)gen;putids++;}',
    'static unsigned mapping; static void (*in_gap)(void);\n'
    'static void gap(void){void (*f)(void)=in_gap;in_gap=NULL;if(f)f();}\n'
    'static void putid_drop(efs_ino_t i,uint32_t ci,uint64_t gen){(void)i;(void)ci;(void)gen;putids++;gap();mapping=0;}')
sub('static void export_forget_unreported(efs_ino_t i,uint32_t ci){(void)i;(void)ci;forgot++;}',
    'static void export_forget_unreported(efs_ino_t i,uint32_t ci){(void)i;(void)ci;forgot++;mapping=0;}')
sub('int main(void){', 'int k201_main(void){')
code += r'''
static int waited, ran;
static void background(void){
 uint32_t s=dcache_slot(7,1);
 if(pthread_mutex_trylock(dcache_io_mu(s))){waited=1;return;}
 pthread_mutex_lock(dcache_mu(s));
 struct dcache_ent *e=entry(7,1);
 if(e&&e->dirty){e->dirty=0;mapping=500;ran++;} /* stolen, put, recorded */
 pthread_mutex_unlock(dcache_mu(s));pthread_mutex_unlock(dcache_io_mu(s));}
int main(void){
 (void)k201_main;
 for(int i=0;i<64;i++)pthread_mutex_init(&g_epoch_mu[i],NULL);
 for(uint32_t i=0;i<DCACHE_SHARDS;i++)pthread_mutex_init(&g_dcache.shard[i],NULL);
 begin("put-gap");
 efs_client_published_note(7,0,CS+100);
 CHECK(efs_client_lost_note(7,0,CS+4196));      /* the give-back's mark: the published size */
 struct dcache_ent *e=add(7,1,100);             /* cut: only bytes below the lost one, not stored */
 e->dirty=1;e->object_gen=101;e->object_seq=e->snap_seq=1;mapping=101;
 t_give_back_drop=7;in_gap=background;
 uint32_t chunks=0,kept=0;uint64_t bytes=0;
 CHECK(!report_drop_rest(7,&chunks,&bytes,&kept));
 CHECK(!in_gap);                               /* the drops ran */
 if(waited)background();
 CHECK(ran==1);
 CHECK(mapping==500);
 if(failures){printf("K625 put gap FAIL: %u checks\n",failures);return 1;}
 printf("K625 put gap PASS: a PUT after the kept chunk keeps its identity (waited=%d)\n",waited);return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k625g-') as d:
    c = Path(d) / 't.c'
    c.write_text(code)
    exe = c.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread',
                   '-I' + str(root / 'include'), str(c), '-o', str(exe)] + ns['cflags'](), check=True)
    sys.exit(subprocess.run(ns['wrap']() + [str(exe)]).returncode)
