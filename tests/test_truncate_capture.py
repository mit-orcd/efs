"""Pure synthetic controls; no producer, live filesystem or natural failure."""
import copy
import importlib.util
import json
from pathlib import Path
import unittest

path = Path(__file__).resolve().parents[1] / "scripts/evidence/truncate-ebusy/capture.py"
spec = importlib.util.spec_from_file_location("truncate_capture", path)
capture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(capture)
IDENTITY = {key: "a" * length for key, length in capture.IDENTITY.items()}
IDENTITY["pid"] = 123


def span(number, phase="operation", operation=1, begin=100, end=200):
    return dict(id=number, operation_id=operation, parent_id=0 if phase == "operation" else 1,
                phase=phase, attempt=1 if phase in {"getattr", "setattr"} else 0,
                inode=42, begin_ns=begin * 1000000, end_ns=end * 1000000,
                deadline_ms=1000, remaining_begin_ms=1000-begin,
                remaining_end_ms=1000-end, result_domain="errno" if phase == "operation" else "efs_rc",
                result=-16 if phase == "operation" else -1, state="complete")


def fixture():
    return dict(schema=1, identity=copy.deepcopy(IDENTITY), joined=True,
                operations_started=1, operations_finished=1,
                spans_started=2, spans_finished=2,
                losses=dict.fromkeys(capture.LOSSES, 0),
                spans=[span(1), span(2, "flush", begin=110, end=120)])


def parse(value, expected=IDENTITY):
    return capture.parse_capture(json.dumps(value).encode(), expected)


class CaptureTests(unittest.TestCase):
    def test_complete_bound_capture(self):
        self.assertEqual(parse(fixture()), fixture())

    def test_identity_refusals(self):
        for key in IDENTITY:
            with self.subTest(key=key):
                value = fixture()
                value["identity"][key] = 124 if key == "pid" else "b" * len(IDENTITY[key])
                with self.assertRaises(capture.CaptureError):
                    parse(value)
        for bad in ({}, dict(IDENTITY, pid=True), dict(IDENTITY, nonce="A"*32)):
            with self.assertRaises(capture.CaptureError):
                parse(fixture(), bad)

    def test_loss_and_join_refusals(self):
        for key in capture.LOSSES:
            value = fixture()
            value["losses"][key] = 1
            with self.assertRaises(capture.CaptureError):
                parse(value)
        for key in ("operations_started", "operations_finished", "spans_started", "spans_finished"):
            value = fixture()
            value[key] += 1
            with self.assertRaises(capture.CaptureError):
                parse(value)
        value = fixture()
        value["joined"] = False
        with self.assertRaises(capture.CaptureError):
            parse(value)

    def test_strict_schema_and_numbers(self):
        for key, bad in (("schema", True), ("schema", 2), ("joined", 1),
                         ("operations_started", True), ("spans", {})):
            value = fixture()
            value[key] = bad
            with self.assertRaises(capture.CaptureError):
                parse(value)
        value = fixture()
        value["payload"] = "must not be retained"
        with self.assertRaises(capture.CaptureError):
            parse(value)
        for key, bad in (("id", True), ("id", 0), ("id", 1 << 64),
                         ("operation_id", 2), ("parent_id", 999), ("inode", 43),
                         ("phase", []), ("phase", "unknown"), ("state", "begin"),
                         ("result_domain", "errno"), ("result", 16), ("result", False),
                         ("attempt", 1), ("end_ns", 1), ("deadline_ms", 0),
                         ("remaining_end_ms", 1), ("raw_path", "/secret")):
            with self.subTest(key=key, bad=bad):
                value = fixture()
                value["spans"][1][key] = bad
                with self.assertRaises(capture.CaptureError):
                    parse(value)

    def test_json_refusals(self):
        for raw in (b"", b"{}", b"[", b"\xff", b" "*(capture.MAX_BYTES+1),
                    b"["*2000+b"]"*2000, b'{"schema":1,"schema":1}',
                    json.dumps(fixture()).replace('1000', 'NaN').encode(),
                    json.dumps(fixture()).replace('1000', 'Infinity').encode()):
            with self.assertRaises(capture.CaptureError):
                capture.parse_capture(raw, IDENTITY)

    def test_absent_and_expired_deadlines_distinct(self):
        value = fixture()
        for record in value["spans"]:
            record.update(deadline_ms=None, remaining_begin_ms=None, remaining_end_ms=None)
        parse(value)
        value["spans"][1]["remaining_begin_ms"] = 0
        with self.assertRaises(capture.CaptureError):
            parse(value)
        value = fixture()
        for record in value["spans"]:
            record.update(deadline_ms=1, remaining_begin_ms=0, remaining_end_ms=0)
        parse(value)

    def test_duplicate_overlap_and_outside_refusals(self):
        for extra in (span(2, "report", begin=120, end=130),
                      span(3, "flush", begin=130, end=140),
                      span(3, "report", begin=115, end=125),
                      span(3, "report", begin=90, end=95), span(3)):
            value = fixture()
            value["spans"].append(extra)
            value["spans_started"] = value["spans_finished"] = 3
            with self.assertRaises(capture.CaptureError):
                parse(value)

    def test_capacity_and_concurrent_operation_identity(self):
        value = fixture()
        value["spans"] = [span(i, operation=i) for i in range(1, capture.MAX_SPANS+1)]
        for key in ("operations_started", "operations_finished", "spans_started", "spans_finished"):
            value[key] = capture.MAX_SPANS
        parse(value)  # Identical clocks and inode do not collapse operation IDs.
        value["spans"].append(span(1025, operation=1025))
        with self.assertRaises(capture.CaptureError):
            parse(value)

    def test_attempts_and_domains(self):
        value = fixture()
        value["spans"][1] = span(2, "getattr", begin=110, end=120)
        parse(value)
        value["spans"][1]["attempt"] = 0
        with self.assertRaises(capture.CaptureError):
            parse(value)
        value["spans"][1].update(phase="invalidate", result_domain="void", result=0)
        parse(value)
        value["spans"][1]["result"] = -1
        with self.assertRaises(capture.CaptureError):
            parse(value)


if __name__ == "__main__":
    unittest.main()
