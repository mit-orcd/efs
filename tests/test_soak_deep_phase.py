import sys
from pathlib import Path
import tempfile
import json
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/soak'))
from deep_phase_probe import Summary,run


class PhaseTest(unittest.TestCase):
    def test_aggregate_cases_depth_and_errors(self):
        s=Summary()
        for case in ('dir_deep_nesting','dir_deep_nesting_beyond_64'):
            for event,duration in [('enter',0),('exit',100),('error',50)]:
                s.add(f'deepstep test={case} op=mkdir event={event} depth=65 pid=123 mono_ns=10 elapsed_ns={duration}'.encode())
        self.assertEqual(len(s.groups),2)
        for g in s.groups.values():self.assertEqual(g,dict(enter=1,exit=1,error=1,total_ns=150,max_ns=100))

    def test_fixed_cardinality_and_no_payload_retention(self):
        s=Summary()
        for i in range(1000):
            s.add(f'deepstep test=dir_deep_nesting op=stat event=exit depth=60 pid={i} mono_ns=10 elapsed_ns=3'.encode())
        self.assertEqual(len(s.groups),1);self.assertEqual(next(iter(s.groups.values()))['exit'],1000)
        for i in range(100):s.add(b'test=dir_deep_nesting event=create pid=1 mono_ns=2')
        self.assertEqual(len(s.phases),32);self.assertEqual(s.dropped,68)

    def test_invalid_input_is_counted_not_stored(self):
        s=Summary()
        for data in [b'x'*513,b'\xff',b'broken',b'test=other event=create pid=1 mono_ns=2',
                     b'deepstep test=dir_deep_nesting op=stat event=exit depth=999 elapsed_ns=1']:
            s.add(data)
        self.assertEqual(s.invalid,5);self.assertEqual(s.groups,{})

    def test_denied_lease_starts_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=Path(tmp);(r/'lease.json').write_text(json.dumps(dict(allow_write=False,valid_until=0)))
            with self.assertRaises(ValueError):run(r)
            self.assertFalse((r/'diag-deep-attempt.json').exists())


if __name__=='__main__':unittest.main()
