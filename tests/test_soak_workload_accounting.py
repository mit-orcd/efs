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

if __name__ == '__main__': unittest.main()
