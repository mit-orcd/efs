#!/usr/bin/env python3
"""Bounded PUT observer: real owner, actual PUT flow, snapshots and mutants.
No FUSE/VM/cluster; clocks and I/O outcomes are deterministic for flow tests.
"""
from pathlib import Path
import importlib.util
import os
import shlex
import stat
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('put_snapshot', ROOT/'scripts/soak/put_phase_snapshot.py')
snapshot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snapshot)

CORE = r'''
#include "put_phase.c"
#include "put_phase_snapshot.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
static uint64_t clock_value=1000000, clock_calls;
static int broken_clock;
uint64_t efs_put_phase_test_clock(int *ok) {
    __atomic_fetch_add(&clock_calls,1,__ATOMIC_RELAXED);
    *ok=!broken_clock; errno=ERANGE;
    return __atomic_fetch_add(&clock_value,1000,__ATOMIC_RELAXED);
}
static void *worker(void *arg) {
    unsigned count=(unsigned)(uintptr_t)arg;
    for(unsigned i=0;i<count;i++) {
        struct efs_put_phase_token a=efs_put_phase_begin(EFS_PP_BODY);
        struct efs_put_phase_token b=efs_put_phase_begin(EFS_PP_ATTEMPT);
        efs_put_phase_end(b,EFS_ERR_BUSY);efs_put_phase_end(a,EFS_OK);
    }
    return NULL;
}
int main(int argc,char **argv) {
    assert(argc==3);
    assert(!efs_put_phase_init(NULL));
    assert(efs_put_phase_init("relative-file")<0);
    struct efs_put_phase_token off=efs_put_phase_begin(EFS_PP_BODY);
    efs_put_phase_end(off,EFS_OK);assert(!clock_calls);
    assert(efs_put_phase_init(argv[1])==1);
    assert(efs_put_phase_init(argv[1])<0);
    unsigned mode=(unsigned)atoi(argv[2]);
    if(mode==0) {
        errno=EDOM;
        struct efs_put_phase_token a=efs_put_phase_begin(EFS_PP_BODY);
        assert(errno==EDOM);efs_put_phase_end(a,EFS_ERR_STALE);assert(errno==EDOM);
        (void)efs_put_phase_begin(EFS_PP_RUN); /* abandoned: explicitly in-flight */
    } else if(mode==1) {
        pthread_t t[32];
        for(unsigned i=0;i<32;i++)assert(!pthread_create(t+i,NULL,worker,(void *)(uintptr_t)500));
        /* The exact production reader, concurrent with producers. */
        for(unsigned pass=0;pass<1000;pass++) {
            struct pp_snapshot out;assert(!pp_snapshot_read(pp,(uint64_t)getpid(),&out));
            assert(!out.invalid && out.attempts<=PP_SLOTS*3);
        }
        for(unsigned i=0;i<32;i++)assert(!pthread_join(t[i],NULL));
    } else if(mode==2) {
        /* Exited thread rows stay owned. OS thread-id reuse cannot merge data. */
        for(unsigned i=0;i<PP_SLOTS+2;i++) {
            pthread_t t;assert(!pthread_create(&t,NULL,worker,(void *)(uintptr_t)1));
            assert(!pthread_join(t,NULL));
        }
        assert(get(pp->h+8)&PP_CAPACITY);
    } else if(mode==3) {
        struct efs_put_phase_token t[5];
        for(unsigned i=0;i<5;i++)t[i]=efs_put_phase_begin(EFS_PP_BODY);
        for(unsigned i=5;i;i--)efs_put_phase_end(t[i-1],EFS_OK);
        assert(get(pp->h+8)&PP_DEPTH);
        (void)efs_put_phase_begin(EFS_PP_COUNT);assert(get(pp->h+8)&PP_INVALID);
    } else if(mode==4) {
        struct efs_put_phase_token t=efs_put_phase_begin(EFS_PP_BODY);
        uint64_t *m=pp->row[t.slot]+2;
        /* Quiescent fault injection of a nearly saturated accumulator. */
        set(m+3,UINT64_MAX-10);
        efs_put_phase_end(t,EFS_OK);
        assert(get(m+3)==UINT64_MAX && (get(pp->h+8)&PP_OVERFLOW));
    } else if(mode==7) {
        uint64_t duration[8]={0,100000,1000000,10000000,50000000,100000000,500000000,1000000000};
        int result[6]={EFS_OK,EFS_ERR_BUSY,EFS_ERR_QUOTA,EFS_ERR_STALE,EFS_ERR_FENCED,EFS_ERR_IO};
        for(unsigned i=0;i<8;i++) {
            struct efs_put_phase_token t=efs_put_phase_begin(EFS_PP_ADMIT);
            __atomic_store_n(&clock_value,t.start+duration[i],__ATOMIC_RELAXED);
            efs_put_phase_end(t,result[i%6]);
        }
    } else if(mode==6) {
        struct efs_put_phase_token t=efs_put_phase_begin(EFS_PP_BODY);
        efs_put_phase_end(t,EFS_OK);
        set(pp->row[t.slot]+1,UINT64_MAX-1);
        t=efs_put_phase_begin(EFS_PP_BODY);assert(!t.active);
        assert(get(pp->h+8)&PP_OVERFLOW);
    } else if(mode==5) {
        broken_clock=1;
        struct efs_put_phase_token t=efs_put_phase_begin(EFS_PP_BODY);
        efs_put_phase_end(t,EFS_ERR_IO);
        assert(get(pp->h+8)&PP_CLOCK);
    }
    printf("%d\n",(int)getpid());return 0;
}
'''


def flow_source():
    # Reuse the existing modeled I/O owners; execute its actual extracted PUT
    # functions, with a new deterministic clock and explicit event transcript.
    namespace = {'__file__': str(ROOT/'tests/test_put_retry_budget.py')}
    original = (ROOT/'tests/test_put_retry_budget.py').read_text()
    exec(compile(original[:original.index('# Moved from the retired')], str(ROOT/'tests/test_put_retry_budget.py'), 'exec'), namespace)
    code = namespace['code'].split('int main(', 1)[0]
    def swap(old, new):  # a stub that moved must fail here, not drop its event
        nonlocal code
        assert old in code, old
        code = code.replace(old, new)
    swap('#include <time.h>', r'''
#include <time.h>
#include <errno.h>
static uint64_t virtual_ns=1000000000, clock_calls;
static char transcript[256];static unsigned event_count;
static void event(unsigned n){assert(event_count<255);transcript[event_count++]=(char)n;transcript[event_count]=0;}
static int virtual_sleep(unsigned us){event(80);virtual_ns+=(uint64_t)us*1000;return 0;}
uint64_t efs_put_phase_test_clock(int *ok){clock_calls++;*ok=1;return virtual_ns;}
''')
    # progress.c, report_clock_ms and the owner's usleep all use the virtual clock
    swap('static int k387(', '__attribute__((unused)) static int k387(')  # only the retry cases call it
    swap('if(stepped)stepped+=attempt_ms;', '')
    swap('sibling,attempt_ms;', 'sibling;')
    swap('uint64_t efs_wait_now_ms(void){struct timespec t;if(stepped)return stepped;'
         'clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}',
         'uint64_t efs_wait_now_ms(void){return virtual_ns/1000000;}')
    swap('static int test_usleep(unsigned us){if(stepped){stepped+=us/1000;return 0;}return usleep(us);}',
         'static int test_usleep(unsigned us){return virtual_sleep(us);}')
    swap('admitted_on[admits%8]=', 'event(65);virtual_ns+=3000000;admitted_on[admits%8]=')
    swap('releases++;}', 'event(82);releases++;}')
    swap('stripes++;return stripe_rc;', 'event(83);virtual_ns+=7000000;stripes++;return stripe_rc;')
    swap('calls++;seen_deadline=deadline;', 'event(84);calls++;seen_deadline=deadline;')
    swap('usleep(5000);', 'virtual_ns+=5000000;')
    return code + r'''
int main(int argc,char **argv){
 assert(argc==3);int scenario=atoi(argv[2]);
 int init=efs_put_phase_init(argv[1]);
 efs_node_id_t nodes[3]={1,2,3};const uint8_t *fragments[3]={0};
 const uint8_t checksums[3][EFS_SUM_SIZE]={{0}};struct efs_put_ticket t;
 for(unsigned i=0;i<5;i++)g_client.nodes[i].id=i+1;
 g_client.node_count=3;terminal=EFS_OK;deadline=report_clock_ms()+1000;
 switch(scenario) {
 case 1:terminal=EFS_ERR_BUSY;recover_busy=1;break;
 case 2:admit_rc=EFS_ERR_STALE;break;
 case 3:stripe_rc=EFS_ERR_BUSY;break;
 case 4:full_slot=2;spare_left=1;g_client.node_count=4;break;
 case 5:deadline=report_clock_ms();break;
 case 6:terminal=EFS_ERR_BUSY;deadline=report_clock_ms()+12;break;
 }
 uint64_t before_deadline=deadline;
 uint64_t clocks_before=clock_calls;
 errno=EDOM;int rc=PUT(&t);assert(errno==EDOM);
 assert(deadline==before_deadline);
 assert(init>0 || clock_calls==clocks_before);
 /* No observer condition may change the ordered model events or its time. */
 printf("%d %s %u %u %u %u %llu %llu\n",rc,transcript,
        calls,admits,releases,stripes,(unsigned long long)deadline,(unsigned long long)virtual_ns);
#if !EFS_PUT_PHASE_DIAGNOSTICS
 assert(!clock_calls);
#endif
 return 0;
}
'''


class PutPhaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='efs-put-phase-')
        cls.work = Path(cls.temp.name)
        cls.core = cls.build('core', CORE, True, include_owner=True)
        cls.reader = cls.work/'reader'
        subprocess.run(shlex.split(os.environ.get('CC','cc')) + ['-O2','-std=gnu11','-Wall','-Wextra','-Werror',
            *shlex.split(os.environ.get('PUT_PHASE_TEST_CFLAGS','')),
            '-I'+str(ROOT/'src/client'),str(ROOT/'scripts/soak/put_phase_read.c'),'-o',str(cls.reader)],check=True)
        flow = flow_source()
        cls.off = cls.build('off', flow, False, flow=True)
        cls.on = cls.build('on', flow, True, flow=True)
        # Deliberate attribution faults, not filesystem behavior mutations.
        cls.bad_pause = cls.build('bad_pause', flow.replace('EFS_PUT_PHASE_VALUE(EFS_PP_PAUSE,', 'EFS_PUT_PHASE_VALUE(EFS_PP_ATTEMPT,'), True, flow=True)
        cls.bad_stripe = cls.build('bad_stripe', flow.replace('efs_put_phase_begin(EFS_PP_STRIPE)', 'efs_put_phase_begin(EFS_PP_COUNT)'), True, flow=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    @classmethod
    def build(cls, name, code, enabled, include_owner=False, flow=False):
        src = cls.work/(name+'.c'); src.write_text(code)
        cmd = shlex.split(os.environ.get('CC', 'cc')) + ['-O2', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
            *shlex.split(os.environ.get('PUT_PHASE_TEST_CFLAGS','')),
            '-DEFS_PUT_PHASE_DIAGNOSTICS='+str(int(enabled)), '-DEFS_PUT_PHASE_TEST',
            '-I'+str(ROOT/'include'), '-I'+str(ROOT/'src/client'), str(src)]
        if enabled and not include_owner:
            cmd.append(str(ROOT/'src/client/put_phase.c'))
        if flow:
            cmd += ['-D_GNU_SOURCE', '-DEFS_WAIT_HOOKS', str(ROOT/'src/client/progress.c')]
        exe = cls.work/name
        subprocess.run(cmd+['-pthread', '-o', str(exe)], check=True, capture_output=True)
        return exe

    def run_core(self, mode):
        path = Path(tempfile.mkdtemp(dir=self.work, prefix='core-'))/'snapshot'
        pid = int(subprocess.check_output([str(self.core), str(path), str(mode)], text=True,timeout=15))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o400)
        fd = os.open(path, os.O_RDONLY)
        try:
            result = snapshot.read_snapshot(fd, pid, self.reader)
        finally:
            os.close(fd)
        return path, pid, result

    def test_entered_completed_inflight_and_errno(self):
        _, _, r = self.run_core(0)
        self.assertTrue(r['complete']); self.assertFalse(r['quiescent'])
        self.assertEqual(r['phases']['body']['completed'], 1)
        self.assertEqual(r['phases']['body']['total_ns'], 1000)
        self.assertEqual(r['phases']['body']['results']['stale'], 1)
        self.assertEqual(r['phases']['run']['in_flight'], 1)
        self.assertEqual(r['phases']['run']['completed'], 0)

    def test_histogram_boundaries_and_return_classes(self):
        _,_,r=self.run_core(7)
        phase=r['phases']['admit']
        self.assertTrue(r['complete'])
        self.assertEqual(phase['histogram'],[1]*8)
        self.assertEqual(phase['max_ns'],1000000000)
        self.assertEqual(phase['total_ns'],1661100000)
        self.assertEqual(list(phase['results'].values()),[2,2,1,1,1,1])

    def test_concurrent_single_writer_rows(self):
        _, _, r = self.run_core(1)
        self.assertTrue(r['complete']); self.assertTrue(r['quiescent'])
        self.assertEqual(r['claimed_rows'], 32)
        for phase in ('body', 'attempt'):
            self.assertEqual(r['phases'][phase]['entered'], 16000)
            self.assertEqual(r['phases'][phase]['completed'], 16000)

    def test_thread_exit_does_not_recycle_rows(self):
        _, _, r = self.run_core(2)
        self.assertFalse(r['complete']); self.assertEqual(r['flags'] & 1, 1)
        self.assertEqual(r['claimed_rows'], 256)
        self.assertEqual(r['phases']['body']['completed'], 256)

    def test_nesting_invalid_overflow_and_clock_failure(self):
        for mode, flag in ((3, 2|16), (4, 8), (6, 8), (5, 4)):
            _, _, r = self.run_core(mode)
            self.assertFalse(r['complete']); self.assertEqual(r['flags'] & flag, flag)
            self.assertTrue(r['quiescent'])
        self.assertEqual(r['phases']['body']['total_ns'], 0)
        self.assertEqual(r['phases']['body']['completed'], 1)

    def test_bounded_reader_and_output(self):
        path, pid, r = self.run_core(0)
        fd = os.open(path, os.O_RDONLY)
        try:
            with self.assertRaises(ValueError): snapshot.read_snapshot(fd, pid+1, self.reader)
        finally:
            os.close(fd)
        # Producer has exited: inject a permanently odd sequence, then let the
        # real native reader demonstrate bounded refusal without a wait.
        path.chmod(0o600)  # producer has exited; test-only corruption
        with path.open('r+b') as stream:
            stream.seek(snapshot.HEADER_WORDS*8+8);stream.write(struct.pack('=Q',1))
        fd=os.open(path,os.O_RDONLY)
        try:
            bad=snapshot.read_snapshot(fd,pid,self.reader)
            self.assertFalse(bad['complete']);self.assertEqual(bad['skipped_rows'],1)
            self.assertLessEqual(bad['read_attempts'],snapshot.SLOTS*3)
        finally:
            os.close(fd)
        self.assertLess(len(snapshot.encode(r)), 65536)
        with self.assertRaises(ValueError): snapshot.encode(r, cap=32)
        with self.assertRaises(ValueError): snapshot.encode(r, cap=65537)
        with self.assertRaises(ValueError): snapshot.encode({'huge': 'x'*65536})

    def test_schema_and_mixed_counter_refusal(self):
        path,pid,_=self.run_core(0)
        path.chmod(0o600)
        with path.open('r+b') as stream:
            stream.seek((snapshot.HEADER_WORDS+3)*8)
            stream.write(struct.pack('=Q',2))  # completed > entered
        fd=os.open(path,os.O_RDONLY)
        try:
            result=snapshot.read_snapshot(fd,pid,self.reader)
            self.assertFalse(result['complete'])
            self.assertGreater(result['invalid_rows'],0)
            self.assertEqual(result['phases']['body']['in_flight'],0)
        finally: os.close(fd)
        with path.open('r+b') as stream:
            stream.seek(8);stream.write(struct.pack('=Q',99))
        fd=os.open(path,os.O_RDONLY)
        try:
            with self.assertRaises(ValueError): snapshot.read_snapshot(fd,pid,self.reader)
        finally: os.close(fd)
        with path.open('r+b') as stream: stream.truncate(64)
        fd=os.open(path,os.O_RDONLY)
        try:
            with self.assertRaises(ValueError): snapshot.read_snapshot(fd,pid,self.reader)
        finally: os.close(fd)

    def flow(self, exe, scenario, name):
        path = self.work/name
        proc = subprocess.Popen([str(exe), str(path), str(scenario)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        output, err = proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 0, err)
        result = None
        if path.exists():
            fd = os.open(path, os.O_RDONLY)
            try: result = snapshot.read_snapshot(fd, proc.pid, self.reader)
            finally: os.close(fd)
        return output, result

    def test_actual_flow_equivalence_totals_and_negative_controls(self):
        # body, admit, run, attempts, pauses, stripe in ms. Deterministic
        # fake owners model the actual production control flow and deadline.
        expected = ((15,3,5,5,0,7), (125,3,115,15,100,7), (3,3,0,0,0,0),
                    (15,3,5,5,0,7), (23,6,10,10,0,7), (0,0,0,0,0,0), (12,3,9,5,4,0))
        for i, totals in enumerate(expected):
            off, empty = self.flow(self.off, i, 'off-'+str(i))
            on, r = self.flow(self.on, i, 'on-'+str(i))
            self.assertEqual(off, on); self.assertIsNone(empty)
            self.assertTrue(r['complete']); self.assertTrue(r['quiescent'])
            self.assertEqual(tuple(r['phases'][p]['total_ns']//1000000 for p in snapshot.PHASES), totals)
            self.assertEqual(r['phases']['body']['completed'], 1)
        _, bad = self.flow(self.bad_pause, 1, 'pause-mutant')
        self.assertNotEqual(bad['phases']['pause']['total_ns'], 100000000)
        self.assertNotEqual(bad['phases']['attempt']['completed'], 3)
        _, bad = self.flow(self.bad_stripe, 0, 'stripe-mutant')
        self.assertFalse(bad['complete'])
        self.assertNotEqual(bad['phases']['stripe']['total_ns'], 7000000)
        # Failed setup must preserve the same operation transcript.
        off, _ = self.flow(self.off, 0, 'off-failed-setup')
        # An existing path is refused; no file is truncated or reset.
        existing=self.work/'exists';existing.write_text('owned')
        proc=subprocess.run([str(self.on),str(existing),'0'],capture_output=True,text=True)
        self.assertEqual(proc.returncode,0,proc.stderr)
        self.assertEqual(proc.stdout,off)
        self.assertEqual(existing.read_text(),'owned')
        proc=subprocess.run([str(self.on),'','0'],capture_output=True,text=True)
        self.assertEqual(proc.returncode,0,proc.stderr)
        self.assertEqual(proc.stdout,off)



if __name__ == '__main__':
    unittest.main()
