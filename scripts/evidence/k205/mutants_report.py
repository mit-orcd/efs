#!/usr/bin/env python3
"""K205 size-report resend mutants. Run in a built, disposable Linux tree:
python3 scripts/evidence/k205/mutants_report.py
Each mutant edits one source line, runs one unit test (rebuilding a C one) and must make it fail; the source is
restored after. No mutant for the report handler's own lines around host_report_submit() (no test runs the handler).
None for publish_ticketed()'s refusal of a ticket that is not ADMITTED: efs_put_ticket_publish_item() refuses the same
ticket inside the publication, so removing one of the two changes no verdict."""
import pathlib
import subprocess
import sys

HOST = "src/server/raft_host.c"
PUB = "src/meta/meta_apply/publish.c"
RULE = "tests/test_txn_batch_apply.py"
APPLY = "tests/test_k122_late_report"
SUBMIT = "tests/test_report_log_coverage.py"

MUTANTS = [
    ("a report is never sent again", HOST, "return host_report_resendable(cmd, clen);", "return host_report_resendable(cmd, clen) && 0;", RULE),
    ("an empty report qualifies", HOST, "if (clen <= HOST_REPORT_PREFIX_LEN || (clen", "if (clen < HOST_REPORT_PREFIX_LEN || (clen", RULE),
    ("a part record qualifies", HOST, " || (clen - HOST_REPORT_PREFIX_LEN) % HOST_REPORT_REC_LEN)\n        return 0;\n    for", ")\n        return 0;\n    if ((clen - HOST_REPORT_PREFIX_LEN) / HOST_REPORT_REC_LEN == 0)\n        return 0;\n    clen -= (clen - HOST_REPORT_PREFIX_LEN) % HOST_REPORT_REC_LEN;\n    for", RULE),
    ("only the first record is read", HOST, "!(flags & HOST_PUB_F_TICKETED))\n            return 0;\n    }", "!(flags & HOST_PUB_F_TICKETED))\n            return 0;\n        break;\n    }", RULE),
    ("any record kind", HOST, "if (cmd[off] != EFS_MD_CMD_PUBLISH || !(flags & HOST_PUB_F_TICKETED))", "if (!(flags & HOST_PUB_F_TICKETED))", RULE),
    ("a record without a ticket", HOST, "!(flags & HOST_PUB_F_TICKETED))", "(flags & 0))", RULE),
    ("a settling record is refused again", HOST, "!(flags & HOST_PUB_F_TICKETED))", "!(flags & HOST_PUB_F_TICKETED) || (flags & HOST_PUB_F_REJECT_GONE))", RULE),
    ("a published ticket refused", PUB, "        return rc;\n    if (state == EFS_PUT_TICKET_PUBLISHED)\n        return EFS_OK;\n    if (state != EFS_PUT_TICKET_ADMITTED)", "        return rc;\n    if (state != EFS_PUT_TICKET_ADMITTED)", APPLY),
    ("a settled ticket answers as a published one", PUB, "    if (state == EFS_PUT_TICKET_PUBLISHED)\n        return EFS_OK;\n    if (state != EFS_PUT_TICKET_ADMITTED)", "    if (state == EFS_PUT_TICKET_PUBLISHED || state == EFS_PUT_TICKET_RETIRED)\n        return EFS_OK;\n    if (state != EFS_PUT_TICKET_ADMITTED)", APPLY),
    ("a rejected ticket answers STALE to a second reject", PUB, "    if (state == EFS_PUT_TICKET_REJECTED) return verdict;\n", "", APPLY),
    ("a retired ticket answers the reject verdict", PUB, "    if (state == EFS_PUT_TICKET_REJECTED) return verdict;\n    return EFS_ERR_STALE;", "    if (state == EFS_PUT_TICKET_REJECTED) return verdict;\n    return verdict;", APPLY),
    ("no release before a forward", HOST, "if (pass && away) {", "if (pass && away && 0) {", SUBMIT),
    ("the leader test inverted", HOST, "!= h->raft_id) << bi;", "== h->raft_id) << bi;", SUBMIT),
    ("an empty batch releases", HOST, "away |= (unsigned)(bat[bi].len && ", "away |= (unsigned)(", SUBMIT),
    ("a release without a hold", HOST, "for (int bi = 0; *held && bi < HOST_NGROUPS; bi++)", "for (int bi = 0; bi < HOST_NGROUPS; bi++)", SUBMIT),
    ("proposed behind a failed log write", HOST, "for (int bi = 0; *log_rc == EFS_OK && bi < HOST_NGROUPS; bi++) {", "for (int bi = 0; bi < HOST_NGROUPS; bi++) {", SUBMIT),
    ("a later refusal hides the first", HOST, "            if (rc == EFS_OK)\n                rc = frc;\n        }\n    }\n    return rc;", "            if (frc != EFS_OK)\n                rc = frc;\n        }\n    }\n    return rc;", SUBMIT),
]

survived = 0
for name, path, old, new, test in MUTANTS:
    source = pathlib.Path(path)
    original = source.read_text()
    if original.count(old) != 1:
        sys.exit("anchor not found once: " + name)
    try:
        source.write_text(original.replace(old, new))
        if test.endswith(".py"):
            ran = subprocess.run([sys.executable, test], capture_output=True, text=True, timeout=300)
            # a harness that does not compile proves nothing about the test
            if "error:" in ran.stderr:
                sys.exit("mutant does not build: " + name + "\n" + ran.stderr[-2000:])
        else:
            built = subprocess.run(["make", "-s", test], capture_output=True, text=True)
            if built.returncode:
                sys.exit("mutant does not build: " + name + "\n" + built.stderr[-2000:])
            ran = subprocess.run(["./" + test, "report_copy"], capture_output=True, text=True, timeout=120)
    finally:
        source.write_text(original)
    survived += ran.returncode == 0
    lines = (ran.stdout + ran.stderr).strip().splitlines()
    said = [x for x in lines if "FAIL" in x or "CHECK" in x or "Assert" in x] or lines
    print("%s: %s (rc=%d) %s" % ("SURVIVED" if ran.returncode == 0 else "killed", name, ran.returncode,
                                 said[0][:140] if said else ""))
subprocess.run(["make", "-s", APPLY], check=True)
print("%d of %d killed" % (len(MUTANTS) - survived, len(MUTANTS)))
sys.exit(1 if survived else 0)
