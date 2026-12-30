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


# One made-up row page per form of a Track line: (Track line, tables it belongs in).
FORMS = (
    ("after 1.0.4", ()),
    ("not in 1.0.6", ()),
    ("dropped from 1.0.5", ()),
    ("was 1.0.6", ()),
    ("was 1.2", ()),
    ("until 1.0.4 has ended", ()),
    ("not in 1.0.5 unless reproduced", ()),
    ("no release planned; dropped from 1.0.5 by the 5 % rule", ()),
    ("release not named; was 1.0.6 until Dec 29, 1.3 before that", ()),
    ("release not decided, Mike's; not in 1.0.4", ()),
    ("not planned, measured on 1.0.2", ()),
    ("release is Mike's decision, not proposed for 1.0.2", ()),
    ("measured, below the bar of 1.0.3", ()),
    ("a later release, not named; out of 1.0.4", ()),
    ("left 1.0.2", ()),
    ("D227 had named 1.0.3, D218 1.0.2", ()),
    ("its repairs 1.2 or 1.4 by size", ()),
    ("named limit of 1.0.2", ()),
    ("a later release, not named; out of 1.0.4; the growing fallocate() stays in 1.0.4 if it stands alone", ()),
    ("1.0.7; was 1.2", ("1.0.7",)),
    ("1.0.4 for the small part; the full repair after 1.0.4, release not named", ("1.0.4",)),
    ("measured in package 1.0.10, no change; package 1.0.12, after 1.0.4", ("1.0.10", "1.0.12")),
    ("measured in package 1.0.8, no change; release not named", ("1.0.8",)),
)


class TrackForms(unittest.TestCase):
    def test_each_form_under_the_right_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            status = Path(tmp) / "status"
            (status / "k").mkdir(parents=True)
            for i, (track, _) in enumerate(FORMS, 1):
                (status / "k" / f"K{i:03d}.md").write_text(
                    f"# K{i}: made-up row for form {i}\n\n- State: OPEN\n- Blocks alpha: no\n"
                    f"- Track: {track}\n- Kind: client, made up\n", encoding="utf-8")
            cmd = [sys.executable, str(SCRIPT), "--status-dir", str(status)]
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            self.assertEqual(subprocess.run(cmd + ["--check"], capture_output=True).returncode, 0)
            text = (status / "index/k-by-release.md").read_text(encoding="utf-8")
            found = {i: [] for i in range(1, len(FORMS) + 1)}
            section = None
            for line in text.splitlines():
                if line.startswith("## "):
                    section = line[3:].rsplit(" (", 1)[0]
                for i in found:
                    if section and line.startswith(f"| [K{i}](../k/K{i:03d}.md) |"):
                        found[i].append(section)
            for i, (track, want) in enumerate(FORMS, 1):
                with self.subTest(track=track):
                    self.assertEqual(found[i], list(want) or ["no release"])


if __name__ == "__main__":
    unittest.main()
