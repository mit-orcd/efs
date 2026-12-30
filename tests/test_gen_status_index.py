#!/usr/bin/env python3
"""scripts/gen_status_index.py on three made-up row pages in a temporary directory."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/gen_status_index.py"

ROWS = {
    "K001.md": "# K1: made-up open row with a long title that must appear whole, even past any width, and a pipe a|b in it\n\n"
               "- State: OPEN\n- Blocks alpha: no\n- Track: proposed 1.0.4\n- Kind: client, made up\n",
    "K002.md": "# K2: made-up verified row\n\n- State: VERIFIED\n- Blocks alpha: no\n- Track: in 1.0.2, released\n- Kind: server, made up\n",
    "K003.md": "# K3: made-up row without a track\n\n- State: VERIFY\n- Blocks alpha: no\n- Kind: metadata store, made up\n",
}


class GenStatusIndex(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.status = Path(self.tmp.name) / "status"
        (self.status / "k").mkdir(parents=True)
        for name, text in ROWS.items():
            (self.status / "k" / name).write_text(text, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_gen(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), "--status-dir", str(self.status), *args],
                              capture_output=True, text=True)

    def test_writes_three_pages_and_check_passes(self):
        self.assertEqual(self.run_gen().returncode, 0)
        idx = self.status / "index"
        for name in ("k-by-state.md", "k-by-release.md", "k-by-area.md"):
            self.assertTrue((idx / name).exists(), name)
        self.assertEqual(self.run_gen("--check").returncode, 0)

    def test_titles_whole_and_states(self):
        self.run_gen()
        state = (self.status / "index/k-by-state.md").read_text(encoding="utf-8")
        self.assertIn("made-up open row with a long title that must appear whole, even past any width, and a pipe a\\|b in it", state)
        self.assertIn("| OPEN | 1 |", state)
        self.assertIn("| VERIFIED | 1 |", state)
        self.assertIn("## OPEN (1)", state)
        self.assertIn("## VERIFY (1)", state)
        self.assertNotIn("## VERIFIED", state)
        self.assertIn("[K1](../k/K001.md)", state)

    def test_release_and_area(self):
        self.run_gen()
        rel = (self.status / "index/k-by-release.md").read_text(encoding="utf-8")
        self.assertIn("## 1.0.4 (1)", rel)
        self.assertIn("## 1.0.2 (1)", rel)
        self.assertIn("## no release (1)", rel)
        area = (self.status / "index/k-by-area.md").read_text(encoding="utf-8")
        self.assertIn("## Client (the mount) (1)", area)
        self.assertIn("## Metadata store and metadata database (1)", area)
        self.assertNotIn("made-up verified row", area)

    def test_check_fails_when_stale(self):
        self.run_gen()
        self.assertEqual(self.run_gen("--check").returncode, 0)
        p = self.status / "index/k-by-state.md"
        p.write_text(p.read_text(encoding="utf-8") + "changed\n", encoding="utf-8")
        self.assertEqual(self.run_gen("--check").returncode, 1)
        (self.status / "k/K003.md").write_text(ROWS["K003.md"].replace("VERIFY", "OPEN"), encoding="utf-8")
        self.run_gen()
        self.assertEqual(self.run_gen("--check").returncode, 0)


if __name__ == "__main__":
    unittest.main()
