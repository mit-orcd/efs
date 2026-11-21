"""No-progress writes remain failures with the exact return preserved."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/soak'))
spec=importlib.util.spec_from_file_location('workload',Path(__file__).resolve().parents[1]/'scripts/soak/workload.py')
w=importlib.util.module_from_spec(spec);spec.loader.exec_module(w)

class NoProgress:
    def __init__(self,result):self.result=result
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def write(self,view):return self.result

class WriteDiagnostics(unittest.TestCase):
    def test_none_and_zero_are_distinct_failures(self):
        for value in [None,0]:
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp:
                with patch.object(w,'open',return_value=NoProgress(value),create=True),patch.object(w,'__file__',str(Path(tmp)/'workload.py')):
                    result=w.operation(tmp,tmp,'test',1,123,'publish')
                self.assertFalse(result['ok'])
                self.assertEqual(result['written'],0)
                self.assertIn('returned '+repr(value),result['message'])
                self.assertIn('requested 262144',result['message'])
                self.assertFalse((Path(tmp)/'test/1').exists())

    def test_short_pwrite_keeps_failure_and_cleanup(self):
        for profile, size, offset in [('sparse',3,1048576),('overwrite',7,4096)]:
            for value in [0,size-1]:
                with self.subTest(profile=profile,value=value), tempfile.TemporaryDirectory() as tmp:
                    with patch.object(w.os,'pwrite',return_value=value) as write, patch.object(w,'__file__',str(Path(tmp)/'workload.py')):
                        result=w.operation(tmp,tmp,'test',1,123,profile)
                    self.assertFalse(result['ok'])
                    self.assertEqual(result['written'],262144)
                    self.assertIn('pwrite returned '+repr(value),result['message'])
                    self.assertIn(f'requested {size} at offset {offset}',result['message'])
                    self.assertEqual(write.call_count,1)
                    self.assertFalse((Path(tmp)/'test/1').exists())
                    detail=__import__('json').loads((Path(tmp)/'failure-detail.json').read_text())
                    self.assertEqual(detail['events'][0]['profile'],profile)

if __name__=='__main__':unittest.main()
