#!/usr/bin/env python3
"""The .efs query cases judge content; their ceiling comes from the catalog."""
import importlib.util,json,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
root=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('posix_query_budget',root/'tests/posix/posix_suite.py')
suite=importlib.util.module_from_spec(spec);spec.loader.exec_module(suite)

HIT=[{'path_hex':b'report.txt'.hex()}]

def reply(generation,entries=(),boot_id=7,period=60,build_ms=40):
    return {'snapshot':{'boot_id':boot_id,'generation':generation,'refresh_ms':period*1000},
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

    def test_second_refresh_is_judged_on_content_and_timed(self):
        self.run_case(find=lambda t:reply(4) if t<50 else reply(5) if t<110 else reply(6,HIT))
        self.assertRegex(suite._CASE_NOTE,r'^write to visible 11[0-9]\.\d s$')

    def test_two_refreshes_without_the_file_fail_at_once(self):
        t=self.fails('two catalog refreshes',find=lambda t:reply(4 if t<5 else 5 if t<9 else 6))
        self.assertLess(t,11)

    def test_no_publish_fails_at_the_five_period_cap(self):
        t=self.fails('published nothing within 5 periods',find=lambda t:reply(4))
        self.assertTrue(300<t<306)

    def test_cap_follows_the_period(self):
        self.assertLess(self.fails('published nothing within 5 periods',find=lambda t:reply(4,period=2)),12)

    def test_publish_is_judged_by_its_own_build(self):
        # A 30 s publish at 120 s is inside 60 s + 2 * (30 s + poll); at 130 s it is late for its own build.
        self.run_case(find=lambda t:reply(4) if t<120 else reply(5,HIT,build_ms=30000))
        self.assertRegex(suite._CASE_NOTE,r'^write to visible 12[0-9]\.\d s$')
        self.fails('published late for its own build',find=lambda t:reply(4) if t<130 else reply(5,build_ms=30000))

    def test_earlier_fast_builds_do_not_judge_a_slow_publish(self):
        # The served snapshot was built in 10 ms; the publish after the write took 30 s and lands at 110 s,
        # inside its own allowance (60 s + 2 * (30 s + poll)). The old rule judged it by the 10 ms build and failed at 62 s.
        self.run_case(find=lambda t:reply(4,build_ms=10) if t<110 else reply(5,HIT,build_ms=30000))
        self.assertRegex(suite._CASE_NOTE,r'^write to visible 11[0-9]\.\d s$')

    def test_another_publisher_keeps_its_own_count(self):
        replies=iter([reply(4),reply(9,boot_id=8),reply(5,HIT)])
        self.run_case(find=lambda t:next(replies))

    def test_unindexed_directory_is_judged_by_the_root_snapshot(self):
        self.fails('two catalog refreshes',find=lambda t:None,
                   stats=lambda t:reply(4 if t<5 else 5 if t<9 else 6))

    def test_no_catalog_at_all_ends_at_the_runner_wall(self):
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
