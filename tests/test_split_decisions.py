#!/usr/bin/env python3
"""Test scripts/split_decisions.py on a small temporary register."""
import collections
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "split_decisions.py"

PREAMBLE = "# Decisions\n\nRead the [entry page](README.md).\n\n"
SECTIONS = [
    ("## D6 (Dec 30, 2026): first decision", "\nFirst body with [K1](k/K1.md).\n\n", "2026-12"),
    ("## D5 — second decision (user, Dec 14)", "\nSecond body. See [D4](#d4--third-decision-user-nov-3).\n\n", "2026-12"),
    ("## D4 — third decision (user, Nov 3)", "\n- Third body.\n- [Architecture](../how-it-works/architecture.md#top)\n\n", "2026-11"),
    ("## D3 (October 12, 2026): fourth decision", "\nFourth body, [external](https://example.com/a).\n\n", "2026-10"),
    ("## D2 — fifth decision without a date", "\nFifth body remains whole.\n\n", "undated"),
    ("## D1 (October 2, 2026): sixth decision", "\nSixth and final body [back](decisions.md).\n", "2026-10"),
]
OTHER = "## Historical ordering\n\nThis section stays here: [catalog](catalog.md).\n\n"


def normalize(text):
    return re.sub(r"\]\(\s*<?[^)\s>]+", "](TARGET", text)


def sections(text):
    result = []
    current = None
    for line in text.splitlines(keepends=True):
        if line.startswith("## "):
            current = [line.rstrip("\n"), []]
            result.append(current)
        elif current is not None:
            current[1].append(line)
    return [(h, "".join(b)) for h, b in result]


class SplitDecisions(unittest.TestCase):
    def test_year_in_heading(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        from split_decisions import month_of
        self.assertEqual(month_of("D267 (Jan 1, 2027): x"), "2027-01")
        self.assertEqual(month_of("D5 (user, Dec 14): until Jan 3, 2027"), "2026-12")

    def test_split_and_second_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            status = root / "docs" / "status"
            status.mkdir(parents=True)
            sample = PREAMBLE
            for n, (heading, body, _) in enumerate(SECTIONS):
                if n == 3:
                    sample += OTHER
                sample += heading + "\n" + body
            index = status / "decisions.md"
            index.write_text(sample, encoding="utf-8")

            def run():
                subprocess.run([sys.executable, str(SCRIPT), "--root", str(root)],
                               check=True, capture_output=True, text=True)

            run()
            result = index.read_text(encoding="utf-8")
            self.assertTrue(result.startswith(PREAMBLE))
            self.assertIn(OTHER, result)
            index_sections = sections(result)
            self.assertEqual(
                [h for h, _ in index_sections if h.startswith("## D")],
                [h for h, _, _ in SECTIONS],
            )
            pages = {p.stem: p.read_text(encoding="utf-8")
                     for p in sorted((status / "decisions").glob("*.md"))}
            self.assertEqual(set(pages), {"2026-10", "2026-11", "2026-12", "undated"})
            self.assertTrue(pages["2026-12"].startswith(
                "# Decisions of December 2026\n\n[Back to decisions](../decisions.md)\n"))

            for heading, body, key in SECTIONS:
                found_index = [b for h, b in index_sections if h == heading]
                self.assertEqual(len(found_index), 1, heading)
                locations = [(k, b) for k, text in pages.items()
                             for h, b in sections(text) if h == heading]
                self.assertEqual(len(locations), 1, heading)
                self.assertEqual(locations[0][0], key, heading)
                self.assertEqual(normalize(locations[0][1]), normalize(body), heading)
                self.assertRegex(
                    found_index[0],
                    r"\AFull text: \[decisions/" + re.escape(key)
                    + r"\.md\]\(decisions/" + re.escape(key) + r"\.md#[^)]+\)\n\Z",
                )

            first = dict(sections(pages["2026-12"]))
            self.assertIn("(../k/K1.md)", first[SECTIONS[0][0]])
            self.assertIn("(../decisions.md#d4--third-decision-user-nov-3)",
                          first[SECTIONS[1][0]])

            def snapshot():
                return {str(p.relative_to(root)): p.read_bytes()
                        for p in root.rglob("*") if p.is_file()}

            before = snapshot()
            run()
            self.assertEqual(before, snapshot())


if __name__ == "__main__":
    unittest.main()
