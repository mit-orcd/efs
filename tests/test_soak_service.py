"""Continuous service keeps its emergency disk guard and bounded logs."""
import importlib.util,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
p=Path(__file__).resolve().parents[1]/'scripts/soak/service.py'
spec=importlib.util.spec_from_file_location('soak_service',p);s=importlib.util.module_from_spec(spec);spec.loader.exec_module(s)
class ServiceTests(unittest.TestCase):
 def test_continuous_rotates_only_two_logs(self):
  with tempfile.TemporaryDirectory() as tmp,patch.object(s.shutil,'disk_usage',return_value=SimpleNamespace(free=10*1024**3)):
   self.assertEqual(s.run(tmp,'owned',[sys.executable,'-c','import os;os.write(1,b"x"*(3*1048576))'],True),0)
   logs=list(Path(tmp).glob('*.log'));self.assertEqual(len(logs),2)
   self.assertTrue(all(p.stat().st_size<=1048576 for p in logs))
   self.assertEqual((Path(tmp)/'owned.exit').read_text(),'0\n')
 def test_low_disk_stops_continuous_owned_child(self):
  with tempfile.TemporaryDirectory() as tmp,patch.object(s.shutil,'disk_usage',return_value=SimpleNamespace(free=s.DISK_FLOOR-1)):
   self.assertNotEqual(s.run(tmp,'owned',[sys.executable,'-c','import time;time.sleep(60)'],True),0)
   self.assertTrue((Path(tmp)/'owned.exit').exists())
if __name__=='__main__':unittest.main()
