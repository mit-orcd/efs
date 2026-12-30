#!/usr/bin/env python3
"""K625: the give-back with a lost byte already standing below the published size (an earlier EIO give-up, the file
published past it since). efs_client_lost_note() keeps the lower byte, so the drop's walk would start there and discard,
with no error recorded (t_give_back_drop), chunks the refused appends never touched.

Sliced: efs_client_give_back_drop(), give_back_blocked(), give_back_prepare() and report_lost_end() on the K201 unit's
mark table, cache entries and drop walk. Required: 0, give-back-kept reason=held, every entry still cached."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[1]
k201 = (root / 'tests/test_k201_ordered_size.py').read_text()
ns = {'__file__': str(root / 'tests/test_k201_ordered_size.py')}
exec(k201.split('with tempfile.TemporaryDirectory')[0], ns)
code, fn, ops = ns['code'], ns['fn'], ns['ops']


def sub(old, new):
    global code
    assert old in code, old  # the fixture is another test's: a stub that moved must fail here
    code = code.replace(old, new)


sub('static const efs_ino_t t_give_back_drop;', 'static efs_ino_t t_give_back_drop;')
sub('int main(void){', 'int k201_main(void){')
code += r'''
static const char *kept_why;
static void efs_client_give_back_kept(efs_ino_t i,const char *why,int rc){(void)i;(void)rc;kept_why=why;}
static uint64_t granted;
static uint64_t efs_client_append_granted(efs_ino_t i){(void)i;return granted;}
static int efs_rw_writing(efs_ino_t i){(void)i;return 0;}
static int pub_accepting(efs_ino_t i){(void)i;return 0;}
static int (*efs_client_size_cut_hook)(efs_ino_t,uint64_t);
static void report_size_cut(efs_ino_t i,uint64_t n){(void)i;(void)n;}
static void wb_loss_ended(efs_ino_t i){(void)i;}
static void wb_error_tell_next(efs_ino_t i){(void)i;}
#define dcache_find dcache_find_meta
''' + '\n'.join([fn('efs_client_lost_clear_if', ops), fn('report_lost_end'), fn('give_back_prepare'),
                 fn('give_back_blocked'), fn('efs_client_give_back_drop')]) + r'''
int main(void){
 (void)k201_main;
 for(int i=0;i<64;i++)pthread_mutex_init(&g_epoch_mu[i],NULL);
 for(uint32_t i=0;i<DCACHE_SHARDS;i++)pthread_mutex_init(&g_dcache.shard[i],NULL);
 begin("older-mark");
 efs_client_published_note(7,0,CS);
 CHECK(efs_client_lost_note(7,CS,2*CS));        /* the earlier give-up */
 efs_client_published_note(7,0,3*CS+100);       /* the file published past it */
 dirty(7,1,4096);                               /* accepted since: an overwrite of published bytes */
 dirty(7,3,4196);                               /* the refused append, from the published size */
 granted=3*CS+4196;
 int dropped_all=efs_client_give_back_drop(7,3*CS+100);
 CHECK(!dropped_all);
 CHECK(kept_why&&!strcmp(kept_why,"held"));
 CHECK(entry(7,1)&&entry(7,1)->dirty&&entry(7,3));
 CHECK(!forgot&&!putids);
 if(failures){printf("K625 older mark FAIL: %u checks\n",failures);return 1;}
 puts("K625 older mark PASS: a standing lost byte keeps the give-back plain");return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k625m-') as d:
    c = Path(d) / 't.c'
    c.write_text(code)
    exe = c.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread',
                   '-I' + str(root / 'include'), str(c), '-o', str(exe)] + ns['cflags'](), check=True)
    sys.exit(subprocess.run(ns['wrap']() + [str(exe)]).returncode)
