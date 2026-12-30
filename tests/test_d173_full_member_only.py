#!/usr/bin/env python3
"""D173: what only a member with fragment storage may do stays behind !metadata_only in efsd.c. git merges a new
call of this kind without a conflict, so the guard is checked here. usage: [EFSD_C]"""
from pathlib import Path
import re
import sys

root = Path(__file__).resolve().parents[1]
# call: what it does on a metadata-only member if the guard is missing
FULL_ONLY = {
    "server_recovery_start": "starts fragment recovery on a member that holds no fragments",
    "server_read_repair_start": "starts K476's read-repair thread on a member that holds no fragments",
    "server_storage_roots_unmarked": "K494 refuses the restart of a member that has no storage directory",
}
NOT_LANDED = {"server_read_repair_start"}


def guarded(text, at):
    """The call's own condition starts '!metadata_only &&', or a block around it is 'if (!metadata_only)'."""
    start = max(text.rfind(c, 0, at) for c in ";{}") + 1
    if re.search(r"if \(!metadata_only &&", text[start:at]):
        return True
    depth = 0
    for i in range(at - 1, -1, -1):
        if text[i] == "}":
            depth += 1
        elif text[i] == "{":
            if depth:
                depth -= 1
            elif re.search(r"if \(!metadata_only\)\s*$", text[:i]):
                return True
    return False


def main(path):
    text = re.sub(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', " ", path.read_text(), flags=re.S)
    bad = []
    for name, effect in FULL_ONLY.items():
        calls = [m.start() for m in re.finditer(r"\b%s\(" % name, text)]
        if not calls:
            # K476 is not on devel yet: require its call once it lands
            if name in NOT_LANDED:
                # Exercise both branches of the guard check even before K476
                # adds its call. Never claim the missing thread ran.
                call = name + "(&server);"
                safe = "if (!metadata_only && " + call[:-1] + " != 0) return;"
                if guarded(call, 0) or not guarded(safe, safe.index(name)):
                    bad.append("%s: guard checker accepted an unsafe call or rejected a safe one" % name)
                else:
                    print("%s absent on this base. Guarded and unguarded examples checked." % name)
            else:
                bad.append("%s: no call found; renamed? update this list" % name)
        elif not all(guarded(text, at) for at in calls):
            bad.append("%s without !metadata_only: %s" % (name, effect))
        else:
            print("PASS %s is behind !metadata_only" % name)
    for line in bad:
        print("FAIL " + line)
    return 1 if bad else 0


sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else root / "src/server/efsd.c"))
