#!/usr/bin/env python3
"""Private producer native controls, exact hook splice, and loss-negative reducer."""
import copy
import importlib.util
import json
import hashlib
import platform
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT/'scripts/evidence/stage3/gh'


def module(name):
    spec = importlib.util.spec_from_file_location(name, HERE/(name+'.py'))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


r, p = module('reduce'), module('prepare')
SOURCE = 'a'*64


class Capture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='efs-gh-test-')
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.directory = Path(cls.tmp.name)
        code = '''#define GH_OUTPUT "PREFIX"
#define GH_SESSION "local-control"
#define GH_SOURCE "SOURCE"
#include "capture.h"
#include <pthread.h>
static void *worker(void *arg) {
 (void)arg;
 for (unsigned i=0;i<4;i++) gh_emit(1,1,i+1,2,39);
 return NULL;
}
int main(int argc, char **argv) {
 (void)argv; errno=ERANGE;
 if (argc>1) { for(unsigned i=0;i<100;i++) gh_emit(2,4,1,0,0); return 0; }
 pthread_t a,b; pthread_create(&a,NULL,worker,NULL); pthread_create(&b,NULL,worker,NULL);
 pthread_join(a,NULL); pthread_join(b,NULL);
 gh_emit(3,1,1,2,0); gh_emit(2,4,1,0,0); gh_emit(4,1,1,2,0);
 return errno!=ERANGE;
}
'''.replace('PREFIX', str(cls.directory/'capture')).replace('"SOURCE"', '"'+SOURCE+'"')
        src = cls.directory/'probe.c'; src.write_text(code)
        binary = cls.directory/'probe'
        command = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread', '-DGH_CAPACITY=32', '-I'+str(HERE)]
        command += shlex.split(os.environ.get('EFS_TEST_CFLAGS', '-O1 -g'))
        subprocess.run(command+[str(src), '-o', str(binary)], check=True, timeout=60)
        subprocess.run([str(binary)], check=True, capture_output=True, timeout=10)
        cls.raw = next(cls.directory.glob('capture.*.jsonl')).read_bytes()
        cls.rows = [json.loads(line) for line in cls.raw.splitlines()]
        subprocess.run([str(binary), 'overflow'], check=True, capture_output=True, timeout=10)
        cls.overflow = [f.read_bytes() for f in cls.directory.glob('capture.*.jsonl') if f.read_bytes()!=cls.raw][0]
        if os.environ.get('GH_TEST_EVIDENCE'):
            out = Path(os.environ['GH_TEST_EVIDENCE']); out.mkdir(parents=True, exist_ok=False)
            files = [HERE/'capture.h', HERE/'prepare.py', HERE/'reduce.py', Path(__file__), ROOT/'src/server/raft_host.c']
            meta = dict(source_commit=subprocess.check_output(['git','rev-parse','HEAD'], cwd=ROOT, text=True).strip(),
                        source_dirty=bool(subprocess.check_output(['git','status','--porcelain'], cwd=ROOT)),
                        sources={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files},
                        binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
                        generated_source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                        command=command+[str(src),'-o',str(binary)], environment=platform.platform(),
                        compiler=subprocess.check_output(shlex.split(os.environ.get('CC','cc'))+['--version'], text=True),
                        timing='native fixture only; no production latency claim')
            (out/'metadata.json').write_text(json.dumps(meta, indent=2)+'\n')
            (out/'events.jsonl').write_bytes(cls.raw)
            (out/'overflow.jsonl').write_bytes(cls.overflow)

    def reduce(self, rows):
        return r.reduce_stream(('\n'.join(json.dumps(row) for row in rows)+'\n').encode(), 'local-control', SOURCE)

    def test_native_census_deduplicates_callbacks(self):
        out = r.summarize([self.raw], 'local-control', SOURCE)
        self.assertEqual(out['committed_entries'], 4)
        self.assertEqual(out['processes'][0]['callbacks'], 8)
        self.assertEqual(len(out['processes'][0]['server_waits']), 1)
        self.assertIsNone(out['writer_blocked_rounds'])
        self.assertIsNone(out['per_file_histogram'])
        self.assertFalse(out['phases_additive'])
        self.assertIsNone(out['handoff_latency_us'])

    def test_index_only_wait_does_not_invent_term(self):
        rows=copy.deepcopy(self.rows)
        for row in rows:
            if row.get('kind') in (3,4):row['c']=0
        out=self.reduce(rows)
        self.assertEqual(out['server_waits'][0]['term'],0)
        self.assertEqual(out['server_waits'][0]['term_constraint'],'unspecified')
        next(row for row in rows if row.get('kind')==1)['c']=0
        with self.assertRaises(ValueError):self.reduce(rows)

    def test_every_record_loss_duplicate_reorder(self):
        for i in range(len(self.rows)):
            with self.subTest(i=i), self.assertRaises(ValueError):
                self.reduce(self.rows[:i]+self.rows[i+1:])
        for rows in (self.rows+self.rows[-1:], self.rows[:2]+self.rows[1:],
                     self.rows[:1]+list(reversed(self.rows[1:-1]))+self.rows[-1:]):
            with self.assertRaises(ValueError): self.reduce(rows)

    def test_overflow_and_terminal_faults(self):
        with self.assertRaises(ValueError): r.reduce_stream(self.overflow, 'local-control', SOURCE)
        for field in ('lost', 'clock_bad', 'incomplete', 'events'):
            rows = copy.deepcopy(self.rows); rows[-1][field] += 1
            with self.subTest(field=field), self.assertRaises(ValueError): self.reduce(rows)

    def test_conflicts_identity_schema(self):
        for field, value in [('session', 'other'), ('source', 'b'*64), ('schema', True), ('pid', 0), ('capacity', 1000000)]:
            rows = copy.deepcopy(self.rows); rows[0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError): self.reduce(rows)
        rows = copy.deepcopy(self.rows)
        commits = [x for x in rows if x.get('kind')==1]
        commits[-1]['c'] += 1
        with self.assertRaises(ValueError): self.reduce(rows)
        with self.assertRaises(ValueError): r.summarize([self.raw, self.raw], 'local-control', SOURCE)

    def test_wait_and_phase_refusals(self):
        for kind, field, value in [(4,'b',999), (4,'ns',1), (2,'a',13), (2,'b',1<<63), (3,'d',1), (2,'d',1)]:
            rows = copy.deepcopy(self.rows)
            next(x for x in rows if x.get('kind')==kind)[field] = value
            with self.subTest(kind=kind, field=field), self.assertRaises(ValueError): self.reduce(rows)

    def test_size_json_and_unknown(self):
        for raw in (b' '* (r.LIMIT+1), self.raw[:-1], self.raw.replace(b'"schema":1', b'"schema":1,"schema":1')):
            with self.assertRaises(ValueError): r.reduce_stream(raw, 'local-control', SOURCE)
        rows = copy.deepcopy(self.rows); rows[1]['unknown'] = 0
        with self.assertRaises(ValueError): self.reduce(rows)

    def test_real_verdict_function_return_paths(self):
        modified = p.instrument((ROOT/'src/server/raft_host.c').read_text())
        def function(name):
            begin = modified.index('static int '+name+'(')
            body = modified.index('{', begin)
            depth = 1; end = body+1
            while depth:
                depth += (modified[end]=='{') - (modified[end]=='}'); end += 1
            return modified[begin:end]
        code = r"""
#include <stdint.h>
#include <assert.h>
struct efs_raft_host {int unused;};
struct efs_arc_view {int unused;};
#define EFS_METRIC_SCOPE(x) ((void)0)
#define EFS_OK 0
static int outcome, arc_outcome, events;
static uint64_t last_rc;
static int write_prof_on(void) {return 0;}
static uint64_t wprof_now(void) {return 1;}
static void wprof_verdict(uint64_t a,uint64_t b,uint64_t c) {(void)a;(void)b;(void)c;}
static int host_wait_applied_own(struct efs_raft_host*h,uint8_t g,uint64_t i,int*p)
{(void)h;(void)g;(void)i;(void)p;return outcome;}
static int host_arc_read(struct efs_raft_host*h,uint8_t g,uint64_t i,struct efs_arc_view*v)
{(void)h;(void)g;(void)i;(void)v;return 1;}
static int host_arc_verdict(struct efs_raft_host*h,int x,struct efs_arc_view*v,uint64_t i,uint64_t t)
{(void)h;(void)x;(void)v;(void)i;(void)t;return arc_outcome;}
static uint64_t host_arc_apply_us(int x,struct efs_arc_view*v,uint64_t i)
{(void)x;(void)v;(void)i;return 1;}
static void gh_emit(unsigned k,uint64_t g,uint64_t i,uint64_t t,uint64_t rc)
{assert(g==2 && i==3 && t==4);assert(k==3 || k==4);events++;last_rc=rc;}
""" + function('gh_wait_verdict_impl') + '\n' + function('host_wait_verdict') + r"""
int main(void) {
 struct efs_raft_host h={0};
 for(int i=-2;i<=2;i++) {
  outcome=i;arc_outcome=7;events=0;
  assert(host_wait_verdict(&h,2,3,4,0)==(i?i:7));
  assert(events==2 && (int64_t)last_rc==(i?i:7));
 }
 return 0;
}
"""
        src = self.directory/'wait.c'; src.write_text(code)
        binary = self.directory/'wait'
        command = shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror']
        command += shlex.split(os.environ.get('EFS_TEST_CFLAGS','-O1 -g'))
        subprocess.run(command+[str(src),'-o',str(binary)], check=True, timeout=60)
        subprocess.run([str(binary)], check=True, timeout=10)

    def test_production_hooks_exact_and_fail_closed(self):
        source = (ROOT/'src/server/raft_host.c').read_text()
        modified = p.instrument(source)
        self.assertIn('gh_emit(1, g->group, index, term', modified)
        self.assertIn('gh_emit(2, (uint64_t)phase, us', modified)
        self.assertIn('int rc = gh_wait_verdict_impl(h, group, idx, term, hint);', modified)
        with self.assertRaises(ValueError): p.instrument(modified)
        with self.assertRaises(ValueError): p.instrument(source.replace('    efs_wprof_add(&g_wprof[phase], us);', ''))


if __name__ == '__main__': unittest.main()
