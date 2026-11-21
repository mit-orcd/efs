"""Continuous monitoring remains bounded across long runtime and restarts."""
from pathlib import Path
import sys,tempfile,json,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/soak'))
from snapshot_ring import record,checkpoint,save_slot

class RingTests(unittest.TestCase):
    def test_bound_and_resume(self):
        with tempfile.TemporaryDirectory() as d:
            for minute in range(0,4000,5):record(d,minute,{'actual_minute':minute})
            files=list(Path(d).glob('*.json'))
            self.assertEqual(len(files),320)
            before={p.name:p.read_bytes() for p in files}
            record(d,3995,{'actual_minute':3996})
            self.assertEqual(before,{p.name:p.read_bytes() for p in files})
            record(d,4000,{'actual_minute':4000})
            self.assertEqual(len(list(Path(d).glob('*.json'))),320)
            self.assertFalse(list(Path(d).glob('*.tmp')))
    def test_checkpoint_schedule_and_late_observation(self):
        self.assertIsNone(checkpoint(4))
        for minute,expected in [(5,(1,5)),(10,(2,10)),(20,(3,20)),(40,(4,40)),(80,(5,80)),(161,(6,160))]:self.assertEqual(checkpoint(minute),expected)
        with tempfile.TemporaryDirectory() as d:
            record(d,161,{'actual_minute':161})
            r=json.loads((Path(d)/'checkpoint-0006.json').read_text())
            self.assertEqual(r['observation'],{'actual_minute':161,'due_minute':160})

if __name__=='__main__':unittest.main()
