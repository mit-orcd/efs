#!/usr/bin/env python3
"""The .efs query cases judge content; their waits are judged by the catalog's own build timing."""
import importlib.util,json,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
root=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('posix_query_budget',root/'tests/posix/posix_suite.py')
suite=importlib.util.module_from_spec(spec);spec.loader.exec_module(suite)

HIT=[{'path_hex':b'report.txt'.hex()}]

def reply(generation,entries=(),boot_id=7,period=60,build_ms=40,start=0.0,built=0.0):
    """start and built are seconds on the test clock, as the server's build_started_ns and built_ns (ns)."""
    return {'snapshot':{'boot_id':boot_id,'generation':generation,'refresh_ms':period*1000,
                        'build_started_ns':int(start*1e9),'built_ns':int(built*1e9)},
            'build':{'total_ms':build_ms},'entries':list(entries)}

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
        # Each build runs 2 s and reports 2 s: starts at 60 s, publishes at 62 s; starts at 120 s, publishes the file at 122 s.
        def healthy(t):
            if t<60:return reply(4)
            if t<62:return reply(4,start=60)
            if t<120:return reply(5,start=60,built=62,build_ms=2000)
            if t<122:return reply(5,start=120,built=62,build_ms=2000)
            return reply(6,HIT,start=120,built=122,build_ms=2000)
        self.run_case(find=healthy)
        self.assertRegex(suite._CASE_NOTE,r'^write to visible 12[0-9]\.\d s$')

    def test_no_build_start_fails_one_period_and_poll_after_the_write(self):
        t=self.fails('no build started within one period plus poll',find=lambda t:reply(4))
        self.assertTrue(60<t<63)

    def test_period_is_the_catalogs_own(self):
        self.assertLess(self.fails('no build started',find=lambda t:reply(4,period=2)),6)

    def test_running_build_never_publishing_is_bounded_only_by_the_case_wall(self):
        t=self.fails('runner',find=lambda t:reply(4,start=60 if t>=60 else 0),wall=300)
        self.assertGreater(t,290)

    def test_slow_publish_inside_its_own_allowance_passes(self):
        # A 30 s build started at 60 s and published at 115 s: 55 s after its start, inside 2 * (30 s + poll).
        self.run_case(find=lambda t:reply(4) if t<60 else reply(4,start=60) if t<115 else reply(5,HIT,start=60,built=115,build_ms=30000))
        self.assertRegex(suite._CASE_NOTE,r'^write to visible 11[0-9]\.\d s$')

    def test_publish_late_for_its_own_build_fails(self):
        self.fails('published late for its own build',
                   find=lambda t:reply(4) if t<60 else reply(4,start=60) if t<130 else reply(5,HIT,start=60,built=130,build_ms=1000))

    def test_running_build_longer_than_twice_its_own_reported_time_fails(self):
        # Reported as 1 s, but it started at 40 s and published at 62 s: the publish rule passes (62 s is inside 63 s), the start rule does not.
        self.fails('running build took longer than twice its own build time',
                   find=lambda t:reply(4) if t<40 else reply(4,start=40) if t<62 else reply(5,HIT,start=40,built=62,build_ms=1000))

    def test_second_refresh_without_the_file_fails(self):
        # Gen 5 publishes at 6 s and gen 6 at 62 s, both without the file: two refreshes after the write.
        def stream(t):
            if t<5:return reply(4)
            if t<6:return reply(4,start=5)
            if t<61:return reply(5,start=5,built=6)
            if t<62:return reply(5,start=61,built=6)
            return reply(6,start=61,built=62)
        self.fails('two catalog refreshes',find=stream)

    def test_unindexed_directory_is_judged_by_the_root_snapshot(self):
        self.fails('two catalog refreshes',find=lambda t:None,
                   stats=lambda t:reply(4 if t<5 else 5 if t<9 else 6,start=0 if t<5 else 5 if t<9 else 8,built=0 if t<5 else 6 if t<9 else 9))

    def test_no_snapshot_at_all_stops_at_five_default_periods(self):
        t=self.fails('reported no snapshot in 5 periods',find=lambda t:None)
        self.assertTrue(300<t<306)

    def test_missing_build_start_fails_closed(self):
        bad=lambda t:{'snapshot':{'boot_id':7,'generation':4,'refresh_ms':60000,'built_ns':0},'build':{'total_ms':1},'entries':[]}
        with self.assertRaises(KeyError):
            self.run_case(find=bad)

    def test_another_publisher_keeps_its_own_count(self):
        replies=iter([reply(4),reply(9,boot_id=8),reply(5,HIT)])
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
