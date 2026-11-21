"""Drive the real scheduler through failure, retry and later slot reuse."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from concurrent.futures import Future

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'scripts/soak'))
spec = importlib.util.spec_from_file_location('soak_workload', root / 'scripts/soak/workload.py')
w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)

class ImmediatePool:
    def __init__(self, **kwargs): pass
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def submit(self, fn, *args):
        f = Future(); f.set_result(fn(*args)); return f

class AccountingTest(unittest.TestCase):
    def test_scheduler_counts_exact_retry_only(self):
        clock = [1000.0]; seen = set()
        def child(cmd, **kwargs):
            seed = int(cmd[-2])
            failed = seed < 4 and seed not in seen
            seen.add(seed)
            result = {'ok': not failed, 'written': 0}
            if failed: result.update(error='OSError', errno=61)
            return SimpleNamespace(returncode=0, stdout=json.dumps(result))
        def sleep(seconds): clock[0] += seconds
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base/'lease.json').write_text(json.dumps({'valid_until':9999,'allow_write':True}))
            with patch.object(w.time,'time',lambda:clock[0]), patch.object(w.time,'sleep',sleep), patch.object(w.subprocess,'run',child), patch.object(w.concurrent.futures,'ThreadPoolExecutor',ImmediatePool), patch.object(w.shutil,'disk_usage',return_value=SimpleNamespace(free=10*1024**3)):
                w.run('/unused','/unused','test',str(base/'status'),1000,160)
            state = json.loads((base/'status/status.json').read_text())
            self.assertGreater(state['stats']['transactions'], 200)
            self.assertEqual(state['stats']['fail'],4)
            self.assertEqual(state['stats']['exact_retry_attempts'],4)
            self.assertNotIn('reproduction_attempts',state['stats'])
            self.assertEqual(state['status'],'COMPLETE_WITH_ISSUES')

class ContinuousTest(unittest.TestCase):
    def test_continuous_requires_lease_and_drains_on_request(self):
        clock=[1000.0];calls=[]
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            def child(cmd,**kwargs):
                calls.append(clock[0])
                if len(calls)==8:(base/'drain.request').touch()
                return SimpleNamespace(returncode=0,stdout=json.dumps({'ok':True,'written':1}))
            def sleep(seconds):
                clock[0]+=seconds
                if clock[0]==1003:
                    (base/'lease.json').write_text(json.dumps({'valid_until':9999,'allow_write':True}))
                if clock[0]>1020:raise AssertionError('continuous scheduler failed to drain')
            with patch.object(w.time,'time',lambda:clock[0]),patch.object(w.time,'sleep',sleep),patch.object(w.subprocess,'run',child),patch.object(w.concurrent.futures,'ThreadPoolExecutor',ImmediatePool),patch.object(w.shutil,'disk_usage',return_value=SimpleNamespace(free=10*1024**3)):
                w.run('/unused','/unused','test',str(base/'status'),1000,None)
            state=json.loads((base/'status/status.json').read_text())
            self.assertIsNone(state['end'])
            self.assertEqual(state['status'],'STOPPED')
            self.assertEqual(state['stats']['transactions'],8)
            self.assertTrue(all(t>=1003 for t in calls))

    def test_drain_waits_for_admitted_children(self):
        clock=[1000.0];pending=[]
        class DelayedPool(ImmediatePool):
            def submit(self,fn,*args):
                f=Future();pending.append((f,fn,args));return f
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            (base/'lease.json').write_text(json.dumps({'valid_until':9999,'allow_write':True}))
            def sleep(seconds):
                clock[0]+=seconds
                (base/'drain.request').touch()
                for f,fn,args in pending:
                    if not f.done():f.set_result(fn(*args))
                if clock[0]>1005:raise AssertionError('admitted children not drained')
            child=lambda *args,**kwargs:SimpleNamespace(returncode=0,stdout=json.dumps({'ok':True,'written':1}))
            with patch.object(w.time,'time',lambda:clock[0]),patch.object(w.time,'sleep',sleep),patch.object(w.subprocess,'run',child),patch.object(w.concurrent.futures,'ThreadPoolExecutor',DelayedPool),patch.object(w.shutil,'disk_usage',return_value=SimpleNamespace(free=10*1024**3)):
                w.run('/unused','/unused','test',str(base/'status'),1000,None)
            state=json.loads((base/'status/status.json').read_text())
            self.assertEqual(len(pending),4)
            self.assertTrue(all(f.done() for f,fn,args in pending))
            self.assertEqual(state['stats']['transactions'],4)
            self.assertEqual(state['status'],'STOPPED')

if __name__ == '__main__': unittest.main()
