#!/usr/bin/env python3
"""W171 landing-page bounds: positive and deliberately oversized controls."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("doc_links", ROOT / "scripts/check_doc_links.py")
GATE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GATE)
HEADER = "## Current\n\n| Effort | Verdict | Home |\n| --- | --- | --- |\n"


class StatusIndexBounds(unittest.TestCase):
    def test_current_landing_page(self):
        self.assertEqual(GATE.status_index_errors((ROOT / "docs/status/README.md").read_text()), [])

    def test_line_boundary(self):
        self.assertEqual(GATE.status_index_errors("\n".join(["x"] * 119)), [])
        self.assertTrue(GATE.status_index_errors("\n".join(["x"] * 120)))

    def test_effort_boundary_and_inline_pipes(self):
        ten = HEADER + "\n".join("| A | `x|y` | owner |" for _ in range(10))
        self.assertEqual(GATE.status_index_errors(ten), [])
        self.assertTrue(GATE.status_index_errors(ten + "\n| extra | owed | owner |"))

    def test_renamed_header_cannot_evade_limit(self):
        eleven = HEADER.replace("Effort", "Task") + "\n".join(
            "| A | owed | owner |" for _ in range(11))
        self.assertTrue(GATE.status_index_errors(eleven))
        self.assertTrue(GATE.status_index_errors("\n".join(
            line.strip("|") for line in eleven.splitlines())))

    def test_pipe_prose_is_not_a_table(self):
        self.assertEqual(GATE.status_index_errors(
            "## Current\n" + "\n".join("A | prose" for _ in range(11))), [])

    def test_other_sections_and_fences_are_not_efforts(self):
        ten = HEADER + "\n".join("| A | owed | owner |" for _ in range(10))
        self.assertEqual(GATE.status_index_errors(ten + "\n```\n| fake | row | owner |\n```\n## Other\n| extra | row | owner |"), [])


if __name__ == "__main__":
    unittest.main()
