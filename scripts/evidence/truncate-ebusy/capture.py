"""Bounded, fail-closed parser for a future truncate observer's frozen export.

This is not a live mmap reader, producer, launcher, or reproduction classifier.
The supervisor supplies independently verified identity after workers join.
"""
import json
import re

MAX_BYTES = 1024 * 1024
MAX_SPANS = 1024
U64_MAX = (1 << 64) - 1
IDENTITY = {
    "nonce": 32, "build_digest": 64, "source_digest": 64,
    "producer_instance": 32, "process_start_digest": 64,
}
LOSSES = {
    "capacity", "contention", "sequence", "depth", "clock", "inconsistent",
    "incomplete",
}
PHASES = {
    "operation", "access", "flush", "refresh", "report", "getattr",
    "setattr", "invalidate",
}
SPAN_KEYS = {
    "id", "operation_id", "parent_id", "phase", "attempt", "inode",
    "begin_ns", "end_ns", "deadline_ms", "remaining_begin_ms",
    "remaining_end_ms", "result_domain", "result", "state",
}


class CaptureError(ValueError):
    """Capture is malformed, incomplete, unbound, or lossy."""


def require(ok, message):
    if not ok:
        raise CaptureError(message)


def keys(value, expected, label):
    require(type(value) is dict and set(value) == expected, label + " fields")


def integer(value, low=0, high=U64_MAX):
    require(type(value) is int and low <= value <= high, "integer range/type")


def identity(value):
    keys(value, set(IDENTITY) | {"pid"}, "identity")
    for key, length in IDENTITY.items():
        require(type(value[key]) is str and
                re.fullmatch("[0-9a-f]{%d}" % length, value[key]) is not None,
                "identity " + key)
    integer(value["pid"], 1, (1 << 31) - 1)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def reject_constant(value):
    raise CaptureError("nonfinite JSON constant: " + value)


def parse_capture(payload, expected_identity):
    """Validate exact v1 JSON bytes; return structurally valid spans.

    No identity or completeness fallback is allowed. Valid spans alone do not
    establish syscall attribution or server causality. No filesystem access.
    """
    identity(expected_identity)
    require(type(payload) is bytes and 0 < len(payload) <= MAX_BYTES,
            "capture byte limit/type")
    try:
        capture = json.loads(payload, object_pairs_hook=unique_object,
                             parse_constant=reject_constant)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise CaptureError("invalid JSON") from exc
    keys(capture, {"schema", "identity", "joined", "operations_started",
                   "operations_finished", "spans_started", "spans_finished",
                   "losses", "spans"}, "capture")
    require(type(capture["schema"]) is int and capture["schema"] == 1,
            "schema")
    identity(capture["identity"])
    require(capture["identity"] == expected_identity, "identity mismatch")
    require(capture["joined"] is True, "workers not joined")
    keys(capture["losses"], LOSSES, "losses")
    for count in capture["losses"].values():
        integer(count)
        require(count == 0, "capture loss")
    spans = capture["spans"]
    require(type(spans) is list and 0 < len(spans) <= MAX_SPANS,
            "span limit/type")
    for key in ("operations_started", "operations_finished",
                "spans_started", "spans_finished"):
        integer(capture[key], 1, MAX_SPANS)
    require(capture["spans_started"] == capture["spans_finished"] == len(spans),
            "span denominator")
    by_id, envelopes = {}, {}
    for span in spans:
        keys(span, SPAN_KEYS, "span")
        for key in ("id", "operation_id", "inode"):
            integer(span[key], 1)
        integer(span["parent_id"])
        integer(span["attempt"], 0, MAX_SPANS)
        integer(span["begin_ns"])
        integer(span["end_ns"])
        require(span["begin_ns"] <= span["end_ns"], "clock regression")
        require(type(span["phase"]) is str and span["phase"] in PHASES,
                "phase")
        require(span["state"] == "complete", "incomplete span")
        require(span["id"] not in by_id, "duplicate span")
        by_id[span["id"]] = span
        deadline = span["deadline_ms"]
        if deadline is None:
            require(span["remaining_begin_ms"] is None and
                    span["remaining_end_ms"] is None, "absent deadline")
        else:
            integer(deadline, 1)
            for side in ("begin", "end"):
                remaining = span["remaining_" + side + "_ms"]
                integer(remaining)
                require(remaining == max(0, deadline - span[side + "_ns"] // 1000000),
                        "remaining budget")
        phase = span["phase"]
        domain = "errno" if phase == "operation" else "void" if phase == "invalidate" else "efs_rc"
        require(span["result_domain"] == domain, "result domain")
        integer(span["result"], -(1 << 31), 0)
        if domain == "void":
            require(span["result"] == 0, "void result")
        require((span["attempt"] > 0) == (phase in {"getattr", "setattr"}),
                "attempt domain")
        if phase == "operation":
            require(span["parent_id"] == 0, "envelope parent")
            require(span["operation_id"] not in envelopes, "duplicate operation")
            envelopes[span["operation_id"]] = span
    require(capture["operations_started"] == capture["operations_finished"] == len(envelopes),
            "operation denominator")
    children = {operation_id: [] for operation_id in envelopes}
    for span in spans:
        if span["phase"] == "operation":
            continue
        envelope = envelopes.get(span["operation_id"])
        require(envelope is not None, "missing envelope")
        require(span["parent_id"] == envelope["id"] and
                span["inode"] == envelope["inode"] and
                span["deadline_ms"] == envelope["deadline_ms"], "span binding")
        require(envelope["begin_ns"] <= span["begin_ns"] <= span["end_ns"] <= envelope["end_ns"],
                "span outside envelope")
        children[span["operation_id"]].append(span)
    # v1 has flat, sequential phases within each operation. Separate operations
    # may overlap; nested operations must export their own envelopes.
    for group in children.values():
        group.sort(key=lambda span: (span["begin_ns"], span["id"]))
        last_end = 0
        seen = set()
        for span in group:
            require(span["begin_ns"] >= last_end, "overlapping phases")
            last_end = span["end_ns"]
            phase_key = (span["phase"], span["attempt"])
            require(phase_key not in seen, "duplicate phase attempt")
            seen.add(phase_key)
    return capture
