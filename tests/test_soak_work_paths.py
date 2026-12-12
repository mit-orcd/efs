"""soak.py accepts work/out directories in a D114 run directory and refuses the live paths."""
import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
spec = importlib.util.spec_from_file_location('soak', ROOT / 'scripts/soak.py')
soak = importlib.util.module_from_spec(spec)
spec.loader.exec_module(soak)


class Reached(Exception):
    pass


class WorkPaths(unittest.TestCase):
    def make(self, work, out):
        with patch.object(Path, 'mkdir', side_effect=Reached):
            soak.Soak(SimpleNamespace(work=Path(work), out=Path(out)))

    def test_run_directory_is_accepted(self):
        for root in ('/data1/efs/runs/r1', '/data1/04'):
            with self.assertRaises(Reached):
                self.make(f'{root}/w', f'{root}/o')

    def test_live_paths_are_refused(self):
        # on a host where the live directory exists, the existing-directory refusal fires first
        for live in ('/data1/efs/n1/w', '/data1/efs/mnt/w', '/data1/efs/orcd-mini-mnt/w',
                     '/data1/efs/mounts/r1/w', '/data1/efs/runs'):
            with self.assertRaisesRegex(ValueError, 'reserved infrastructure path|refusing existing directory'):
                self.make(live, '/data1/efs/runs/r1/o')


if __name__ == '__main__':
    unittest.main()
