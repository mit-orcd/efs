#!/usr/bin/env python3
"""K205 piece B mutants. Run in a built, disposable Linux tree: python3 scripts/evidence/k205/mutants_piece_b.py
Each mutant edits one source line, rebuilds one unit test and must make it fail; the source is restored after."""
import pathlib
import subprocess
import sys

ROWS = "src/meta/meta_apply/rows.c"
APPEND = "src/meta/meta_apply/append.c"
LANES = "src/meta/meta_apply/lanes.c"
TXN = "tests/test_txn"
APP = "tests/test_append_transaction"
RAISES = "return now.seq >= old.seq && now.bar_gen >= old.bar_gen && (now.seq > old.seq || now.bar_gen > old.bar_gen);"

MUTANTS = [
    ("counter never rises", APPEND, "    ++ln->bar_gen;\n", "", APP),
    ("capture wraps the counter", APPEND, "if (stamp.bar_gen == UINT64_MAX) return EFS_ERR_OVERFLOW;", "", APP),
    ("apply check wraps the counter", APPEND, " || before.bar_gen == UINT64_MAX)", ")", APP),
    ("sequence may fall", LANES, RAISES, RAISES.replace("now.seq >= old.seq && ", ""), TXN),
    ("counter may fall", LANES, RAISES, RAISES.replace("now.bar_gen >= old.bar_gen && ", ""), TXN),
    ("counter rise not accepted", LANES, RAISES, RAISES.replace(" || now.bar_gen > old.bar_gen", ""), TXN),
    ("sequence rise not accepted", LANES, RAISES, RAISES.replace("now.seq > old.seq || ", ""), TXN),
    ("counter not stored", ROWS, "be64(p + 88, l->bar_gen);", "be64(p + 88, 0);", APP),
    ("old 88-byte row accepted", ROWS, "if (n != LANE_VAL && (n < 24 || n > 48))",
     "if (n != LANE_VAL && n != 88 && (n < 24 || n > 48))", TXN),
]

survived = 0
for name, path, old, new, test in MUTANTS:
    source = pathlib.Path(path)
    original = source.read_text()
    if original.count(old) != 1:
        sys.exit("anchor not found once: " + name)
    try:
        source.write_text(original.replace(old, new))
        built = subprocess.run(["make", "-s", test], capture_output=True, text=True)
        if built.returncode:
            sys.exit("mutant does not build: " + name + "\n" + built.stderr[-2000:])
        ran = subprocess.run(["./" + test], capture_output=True, text=True, timeout=120)
    finally:
        source.write_text(original)
    survived += ran.returncode == 0
    lines = (ran.stdout + ran.stderr).strip().splitlines()
    print("%s: %s (rc=%d) %s" % ("SURVIVED" if ran.returncode == 0 else "killed", name, ran.returncode,
                                 lines[-1][:140] if lines else ""))
subprocess.run(["make", "-s", TXN, APP], check=True)
for test in (TXN, APP):
    subprocess.run(["./" + test], check=True, capture_output=True)
print("mutants: %d of %d killed; restored tree passes" % (len(MUTANTS) - survived, len(MUTANTS)))
sys.exit(1 if survived else 0)
