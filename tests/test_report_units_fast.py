#!/usr/bin/env python3
"""E2: no-unit REPORT shaping performs no allocation, sort or array copy.
Reuse the publication-unit test's C fixture without executing its driver.
An optional source argument permits baseline and mutant checks.
"""
import ast
import os
import shlex
from pathlib import Path
import subprocess
import sys
import tempfile
import unit_block
from sanitize_env import cflags, timeout, wrap

root = Path(__file__).resolve().parents[1]
s = Path(sys.argv[1]).read_text() if len(sys.argv) > 1 else (root / 'src/client/write.c').read_text()
fixture = ast.parse((root / 'tests/test_pub_units.py').read_text())
expr = next(n.value for n in fixture.body if isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == 'code' for t in n.targets))
code = eval(compile(ast.Expression(expr), '<publication fixture>', 'eval'),
            {'s': s, 'block': unit_block.block(s), 'unit_block': unit_block})
code = code[:code.index('int main(void)')]
# Count calls only in the production shaping function. Wrappers also allow
# failure injection without changing production allocators or adding toggles.
instrument = r'''
static unsigned allocations, sorts, copies;
static int fail_alloc;
static void *count_malloc(size_t n) { allocations++; return fail_alloc ? NULL : malloc(n); }
static void *count_calloc(size_t n, size_t z) { allocations++; return fail_alloc ? NULL : calloc(n,z); }
static void *count_realloc(void *p, size_t n) { allocations++; return fail_alloc ? NULL : realloc(p,n); }
static void count_sort(void *p, size_t n, size_t z, int (*cmp)(const void *,const void *))
{ sorts++; qsort(p,n,z,cmp); }
static void *count_copy(void *d,const void *s,size_t n) { copies++; return memcpy(d,s,n); }
static void (*before_lock)(void);
static int shape_lock(pthread_mutex_t *mu) {
    if (before_lock && mu == &g_unit_mu) {
        void (*hook)(void) = before_lock; before_lock = NULL; hook();
    }
    return pthread_mutex_lock(mu);
}
#define malloc count_malloc
#define calloc count_calloc
#define realloc count_realloc
#define qsort count_sort
#undef memcpy
#define memcpy count_copy
#define pthread_mutex_lock shape_lock
'''
a = code.index('static int report_units_shape(', code.index('static __thread const struct efs_chunk_rec *unit_sort_recs'))
b = code.index('/* After a successful REPORT:', a)
code = code[:a] + instrument + code[a:b] + '\n#undef malloc\n#undef calloc\n#undef realloc\n#undef qsort\n#undef memcpy\n#undef pthread_mutex_lock\n' + code[b:]
code += r'''
static void *create_writer(void *unused) {
    (void)unused;
    assert(BEGIN(0, CS - 1, 2) == EFS_OK);
    return NULL;
}
static void writer_before_shape_lock(void) {
    pthread_t thread;
    assert(!pthread_create(&thread,NULL,create_writer,NULL));
    assert(!pthread_join(thread,NULL));
}
static void no_units(struct efs_chunk_rec *r, uint64_t *seq, uint32_t n) {
    struct unit_sent *sent = NULL;
    struct report_held *held = NULL;
    uint32_t ns = 99, nh = 0, count = n;
    struct efs_chunk_rec expected[4]; uint64_t expected_seq[4];
    assert(n <= 4);
    for (uint32_t i=0;i<n;i++) {
        r[i].publish_flags |= EFS_CHUNK_REC_F_UNIT_NEXT;
        expected[i] = r[i];
        expected[i].publish_flags &= ~EFS_CHUNK_REC_F_UNIT_NEXT;
        expected_seq[i] = seq[i];
    }
    allocations=sorts=copies=0; fail_alloc=0;
    assert(report_units_shape(r,seq,&count,&sent,&ns,&held,&nh)==EFS_OK);
    fail_alloc=0;
    assert(count==n && ns==0 && nh==0 && !sent && !held);
    assert(!memcmp(r,expected,n*sizeof(*r)) && !memcmp(seq,expected_seq,n*sizeof(*seq)));
    printf("no-unit calls: allocations=%u sorts=%u copies=%u\n", allocations, sorts, copies);
    fflush(stdout);
    assert(allocations==0 && sorts==0 && copies==0);
    fail_alloc=1;
    assert(report_units_shape(r,seq,&count,&sent,&ns,&held,&nh)==EFS_OK);
    fail_alloc=0;
    assert(allocations==0 && sorts==0 && copies==0);
}
int main(void) {
    struct efs_wait_scope scope; efs_wait_scope_enter(&scope,0);
    struct efs_chunk_rec r[4] = {rec(9,8,88),rec(7,3,33),rec(9,1,11),rec(7,0,22)};
    uint64_t seq[4] = {800,300,100,200};
    no_units(r,seq,4);
    /* Empty prepared row and unrelated live unit are both inapplicable. */
    pthread_mutex_lock(&g_unit_mu);
    assert(unit_find(7,1));
    pthread_mutex_unlock(&g_unit_mu);
    struct efs_unit_writer other = {0};
    assert(efs_client_unit_begin(22, CS-1, 2, &other)==EFS_OK);
    struct unit_gate gate = {0};
    unit_gate_raise(&gate,7); t_unit_gate=&gate;
    no_units(r,seq,4);
    assert(!gate.up && !g_unit_gates);
    t_unit_gate=NULL;
    /* A real writer completes registration immediately before the first
     * shaping lock. The locked decision must see it and hold both records.
     * No sleeps, and no reliance on scheduler timing. */
    before_lock=writer_before_shape_lock;
    r[0]=rec(7,1,2); r[1]=rec(7,0,1);
    landed(0,1); landed(1,2);
    struct unit_sent *sent=NULL; struct report_held *held=NULL;
    uint32_t n=2,ns=0,nh=0;
    assert(report_units_shape(r,seq,&n,&sent,&ns,&held,&nh)==EFS_OK);
    assert(!before_lock && n==0 && ns==0 && nh==2);
    free(held); held=NULL; nh=0;
    unit_gate_raise(&gate,7); t_unit_gate=&gate;
    r[0]=rec(7,1,2); r[1]=rec(7,0,1); n=2;
    assert(report_units_shape(r,seq,&n,&sent,&ns,&held,&nh)==EFS_OK);
    assert(n==0 && nh==2 && gate.up);
    free(held); held=NULL; nh=0;
    END(0,CS-1,2);
    /* Applicable-unit allocation failure keeps caller arrays and count. */
    r[0]=rec(7,1,2); r[1]=rec(7,0,1); n=2;
    struct efs_chunk_rec before[2]; memcpy(before,r,sizeof(before));
    fail_alloc=1;
    assert(report_units_shape(r,seq,&n,&sent,&ns,&held,&nh)==EFS_ERR_NOMEM);
    fail_alloc=0;
    assert(n==2 && ns==0 && nh==0 && !memcmp(before,r,sizeof(before)) && gate.up);
    assert(report_units_shape(r,seq,&n,&sent,&ns,&held,&nh)==EFS_OK);
    assert(n==2 && ns==1 && nh==0 && !gate.up);
    assert(r[0].chunk_index==0 && r[1].chunk_index==1);
    assert(r[0].publish_flags&EFS_CHUNK_REC_F_UNIT_NEXT);
    assert(!(r[1].publish_flags&EFS_CHUNK_REC_F_UNIT_NEXT));
    free(sent);
    efs_wait_scope_leave(&scope);
    puts("E2 PASS: inapplicable-unit reports: allocations=0 sorts=0 copies=0; writer linearization, gates, NOMEM retained");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-report-unit-fast-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    cmd = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11','-D_GNU_SOURCE','-Wall','-Wextra','-Werror','-Wno-unused-function',
                    '-pthread','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),
                    str(root/'src/client/progress.c'),'-o',str(p.with_suffix(''))]
    cmd += cflags() + shlex.split(os.environ.get('EXTRA_CFLAGS', ''))
    subprocess.run(cmd,check=True)
    subprocess.run(wrap()+[str(p.with_suffix(''))],check=True,timeout=timeout(10))
