import importlib.util
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('lease_writer', Path(__file__).resolve().parents[1]/'scripts/soak/lease_writer.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class LeaseTest(unittest.TestCase):
    def test_failed_replace_preserves_old_and_removes_temp(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'lease.json'; old={'allow_write':False,'valid_until':1};m.publish(p,old)
            with patch.object(m.os,'replace',side_effect=OSError('injected')):
                with self.assertRaises(OSError):m.publish(p,{'allow_write':True,'valid_until':90})
            self.assertEqual(json.loads(p.read_text()),old)
            self.assertEqual(list(Path(tmp).iterdir()),[p])
            m.publish(p,{'allow_write':True,'valid_until':90})
            self.assertEqual(json.loads(p.read_text())['valid_until'],90)

if __name__ == '__main__':unittest.main()
