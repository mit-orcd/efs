#!/usr/bin/env python3
"""The .efs query cases judge content; their waits are judged by the catalog's build counters.

The catalog counts its attempts: build_seq at each start, build_done_seq when each ends
(success or failure). Only these counters are compared, so a clock step cannot fake a build."""
import importlib.util,json,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
root=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('posix_query_budget',root/'tests/posix/posix_suite.py')
suite=importlib.util.module_from_spec(spec);spec.loader.exec_module(suite)

HIT=[{'path_hex':b'report.txt'.hex()}]

def reply(generation,entries=(),seq=0,done=0,boot_id=7,period=60,build_ms=40,start=0):
    """seq and done are the catalog's counters; start is build_started_ns in seconds (display only)."""
    return {'snapshot':{'boot_id':boot_id,'generation':generation,'refresh_ms':period*1000,
                        'build_seq':seq,'build_done_seq':done,'build_started_ns':int(start*1e9),'built_ns':0},
            'build':{'total_ms':build_ms},'entries':list(entries)}

def stream(*phases):
    """phases: (until_t, kwargs-for-reply); the first phase whose until_t is above t answers."""
    def answer(t):
        for until,kw in phases:
            if t<until:return reply(**kw)
        return reply(**phases[-1][1])
    return answer

class QueryCase(unittest.TestCase):
    def run_case(self,find,stats=lambda t:None,wall=600):
        """find/stats: seconds since the write -> reply, or None for exit 75."""
        now=[0.0]
        def output(argv,timeout):
            self.assertLessEqual(timeout,min(30,wall-now[0])+1e-9)
            answer=(stats if argv[1].endswith('stats') else find)(now[0])
            now[0]+=.1
            if answer is None:raise subprocess.CalledProcessError(suite.EFS_NOT_INDEXED_EXIT,argv)
            return json.dumps(answer).encode()
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'.efs';path.mkdir();(path/'find').touch()
            suite._CASE_NOTE=''
            with patch.dict(suite.os.environ,{'EFS_POSIX_CASE_TIMEOUT_S':str(wall)}), \
                 patch.object(suite.time,'monotonic',side_effect=lambda:now[0]), \
                 patch.object(suite.time,'sleep',side_effect=lambda n:now.__setitem__(0,now[0]+n)), \
                 patch.object(suite.subprocess,'check_output',side_effect=output):
                self.ended=now
                suite.virt_find_query(td)

    def fails(self,message,**kw):
        with self.assertRaises(suite.Fail) as failed:
            self.run_case(**kw)
        self.assertFalse(failed.exception.soft)
        self.assertIn(message,str(failed.exception))
        return self.ended[0]

    def test_healthy_catalog_publishes_on_its_cadence(self):
        # Attempt 1: running 60-62 s, done at 62 s (publishes). Attempt 2: running 120-122 s, publishes the file at 122 s.
        self.run_case(find=stream((60,dict(generation=4)),(62,dict(generation=4,seq=1)),
                                  (120,dict(generation=5,seq=1,done=1,build_ms=2000)),
                                  (122,dict(generation=5,seq=2,done=1,build_ms=2000)),
                                  (1e9,dict(generation=6,seq=2,done=2,build_ms=2000,entries=HIT))))
        self.assertRegex(suite._CASE_NOTE,r'^write to visible 12[0-9]\.\d s$')

    def test_refused_first_capture_then_success_passes(self):
        # The first attempt fails at 62 s without a publish; the retry starts 60 s later, the period after that failure.
        self.run_case(find=stream((60,dict(generation=4)),(62,dict(generation=4,seq=1)),
                                  (122,dict(generation=4,seq=1,done=1)),
                                  (124,dict(generation=4,seq=2,done=1)),
                                  (1e9,dict(generation=5,seq=2,done=2,build_ms=2000,entries=HIT))))
        self.assertRegex(suite._CASE_NOTE,r'^write to visible 12[0-9]\.\d s$')

    def test_refused_attempt_then_nothing_fails_at_period_plus_poll(self):
        # The attempt starts and is refused within one sample (seq and done move together), then the catalog never builds again.
        t=self.fails('no build started within one period plus poll',
                     find=stream((60,dict(generation=4)),(1e9,dict(generation=4,seq=1,done=1))))
        self.assertTrue(120<t<124)

    def test_failed_attempt_that_never_restarts_fails(self):
        t=self.fails('no build started within one period plus poll',
                     find=stream((60,dict(generation=4)),(62,dict(generation=4,seq=1)),(1e9,dict(generation=4,seq=1,done=1))))
        self.assertTrue(122<t<124)

    def test_clock_step_does_not_matter(self):
        # build_started_ns goes backwards in the catalog's clock; the counters are the only judge.
        self.run_case(find=stream((60,dict(generation=4,start=1e6)),(62,dict(generation=4,seq=1,start=1e6-62)),
                                  (120,dict(generation=5,seq=1,done=1,build_ms=2000,start=1e6-120)),
                                  (122,dict(generation=5,seq=2,done=1,build_ms=2000,start=1e6-500)),
                                  (1e9,dict(generation=6,seq=2,done=2,build_ms=2000,entries=HIT,start=-5))))
        self.assertRegex(suite._CASE_NOTE,r'^write to visible 12[0-9]\.\d s$')

    def test_no_build_start_fails_one_period_and_poll_after_the_write(self):
        t=self.fails('no build started within one period plus poll',find=lambda t:reply(4))
        self.assertTrue(60<t<63)

    def test_period_is_the_catalogs_own(self):
        self.assertLess(self.fails('no build started',find=lambda t:reply(4,period=2)),6)

    def test_running_build_never_ending_is_bounded_only_by_the_case_wall(self):
        t=self.fails('runner',find=stream((60,dict(generation=4)),(1e9,dict(generation=4,seq=1))),wall=300)
        self.assertGreater(t,290)

    def test_slow_publish_inside_its_own_allowance_passes(self):
        # A 30 s build started at 60 s and published at 115 s: inside one period plus 2 * (30 s + poll).
        self.run_case(find=stream((60,dict(generation=4)),(115,dict(generation=4,seq=1)),
                                  (1e9,dict(generation=5,seq=1,done=1,entries=HIT,build_ms=30000))))
        self.assertRegex(suite._CASE_NOTE,r'^write to visible 11[0-9]\.\d s$')

    def test_publish_late_for_its_own_build_fails(self):
        self.fails('published late for its own build',
                   find=stream((60,dict(generation=4)),(130,dict(generation=4,seq=1)),
                               (1e9,dict(generation=5,seq=1,done=1,entries=HIT,build_ms=1000))))

    def test_running_build_longer_than_twice_its_own_reported_time_fails(self):
        # First seen running at 40 s; publishes at 62 s, reporting a 1 s build: 22 s of running is over 2 * (1 s + poll).
        self.fails('running build took longer than twice its own build time',
                   find=stream((40,dict(generation=4)),(62,dict(generation=4,seq=1)),
                               (1e9,dict(generation=5,seq=1,done=1,entries=HIT,build_ms=1000))))

    def test_second_refresh_without_the_file_fails(self):
        # Gen 5 publishes at 6 s and gen 6 at 62 s, both without the file: two refreshes after the write.
        self.fails('two catalog refreshes',find=stream((5,dict(generation=4)),(6,dict(generation=4,seq=1)),
                                                      (61,dict(generation=5,seq=1,done=1)),
                                                      (62,dict(generation=5,seq=2,done=1)),
                                                      (1e9,dict(generation=6,seq=2,done=2))))

    def test_unindexed_directory_is_judged_by_the_root_snapshot(self):
        self.fails('two catalog refreshes',find=lambda t:None,
                   stats=stream((5,dict(generation=4)),(6,dict(generation=4,seq=1)),
                                (65,dict(generation=5,seq=1,done=1)),(66,dict(generation=5,seq=2,done=1)),
                                (1e9,dict(generation=6,seq=2,done=2))))

    def test_no_snapshot_at_all_stops_at_five_default_periods(self):
        t=self.fails('reported no snapshot in 5 periods',find=lambda t:None)
        self.assertTrue(300<t<306)

    def test_missing_build_counter_fails_closed(self):
        bad=lambda t:{'snapshot':{'boot_id':7,'generation':4,'refresh_ms':60000,'build_started_ns':0,'built_ns':0},'build':{'total_ms':1},'entries':[]}
        with self.assertRaises(KeyError):
            self.run_case(find=bad)

    def test_another_publisher_keeps_its_own_count(self):
        replies=iter([reply(4),reply(9,boot_id=8),reply(5,HIT,seq=1,done=1)])
        self.run_case(find=lambda t:next(replies))

    def test_no_catalog_reply_ends_at_the_runner_wall(self):
        self.assertLess(self.fails('runner',find=lambda t:None,wall=30),30)

    def test_other_command_failure_stays_hard(self):
        def output(argv,timeout):
            raise subprocess.CalledProcessError(1,argv)
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'.efs';path.mkdir();(path/'find').touch()
            with patch.object(suite.subprocess,'check_output',side_effect=output):
                with self.assertRaises(subprocess.CalledProcessError):
                    suite.virt_find_query(td)

    def test_runner_wall_is_above_the_default_ceiling(self):
        for case in (suite.virt_find_query,suite.virt_stats_readable):
            self.assertGreater(case._posix_timeout,2*60+60)

if __name__=='__main__':unittest.main()
