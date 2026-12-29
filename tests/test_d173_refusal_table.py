#!/usr/bin/env python3
"""D173: the metadata-only refusal table is a deny list, so every command tag, message type and row kind
the headers name must be refused by src/server/metadata_only.h or listed in metadata_only_allowed.txt beside it."""
import pathlib
import re
import subprocess
from fixture_work import fixture_work
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent

def read(path):
    return re.sub(r"/\*.*?\*/", "", (ROOT / path).read_text(), flags=re.S)


def names():
    commands = re.findall(r"^#define (EFS_MD_(?:CMD|REQ)_\w+)[ \t]+\d", read("include/efs/meta_cmd.h"), re.M)
    kinds = re.findall(r"^#define (EFS_KV_KIND_\w+)[ \t]+\d", read("include/efs/kv_key.h"), re.M)
    enum = re.search(r"enum efs_msg_type \{(.*?)^\};", read("include/efs/protocol.h"), re.M | re.S).group(1)
    messages = re.findall(r"^\s*(EFS_MSG_\w+)\s*[=,\n]", enum, re.M)
    return [[n for n in group if "RESERVED" not in n] for group in (commands, kinds, messages)]


def run(source):
    with fixture_work() as tmp:
        c, exe = pathlib.Path(tmp) / "t.c", pathlib.Path(tmp) / "t"
        c.write_text(source)
        subprocess.run(["cc", "-std=c11", "-D_GNU_SOURCE", f"-I{ROOT / 'include'}", f"-I{ROOT / 'src/server'}",
                        str(c), "-o", str(exe)], check=True)
        return subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout


def refused(commands, kinds, messages):
    calls = [f"cmd[0] = {n}; P({n}, metadata_only_command_refused(cmd, 1));" for n in commands]
    calls += [f"prep[27] = {n}; P({n}, metadata_only_prepare_refused(prep, sizeof(prep)));" for n in kinds]
    calls += [f"P({n}, metadata_only_rpc_refused({n}, NULL, 0));" for n in messages]
    source = """#include <stdio.h>
#include "metadata_only.h"
#define P(n, r) printf("%%s %%d\\n", #n, r)
int main(void)
{
    uint8_t cmd[1], prep[31] = { [0] = EFS_MD_CMD_PREPARE, [1] = EFS_TXN_EXCL, [18] = 1, [24] = 3 };
    %s
    return 0;
}
""" % "\n    ".join(calls)
    out = run(source)
    return {n for n, r in (line.split() for line in out.splitlines()) if r != "0"}  # 2: undecodable, refused too


def session_subs():
    """CMD_SESSION stays allowed; of its sub-commands exactly the delegation calls are refused."""
    header = read("include/efs/meta_cmd.h")
    want = {int(re.search(rf"^#define EFS_MD_SESS_{n}[ \t]+(\d+)", header, re.M).group(1))
            for n in ("DELEGATE", "DELEG_MIRROR", "DELEG_SYNC")}
    source = """#include <stdio.h>
#include "metadata_only.h"
int main(void)
{
    uint8_t cmd[2] = { EFS_MD_CMD_SESSION };
    for (int sub = 0; sub < 256; sub++) {
        cmd[1] = sub;
        if (metadata_only_command_refused(cmd, 2)) printf("%d\\n", sub);
    }
    return 0;
}
"""
    got = {int(n) for n in run(source).split()}
    assert got == want, f"CMD_SESSION sub-commands refused: {sorted(got)}, want {sorted(want)}"
    print(f"CMD_SESSION: subs {sorted(got)} refused, the rest allowed PASS")


def main():
    groups = names()
    assert all(len(group) > 50 for group in groups), f"header parse lost names: {[len(g) for g in groups]}"
    denied = refused(*groups)
    text = (ROOT / "src/server/metadata_only_allowed.txt").read_text()
    lists = dict(re.findall(r"^\[([^]]+)\]\n([^\[]*)", text, re.M))
    for what, prefix, group in zip(("command", "row kind", "message"), ("EFS_MD_", "EFS_KV_KIND_", "EFS_MSG_"), groups):
        replies = {prefix + name for name in lists["reply"].split()} if what == "message" else set()
        allowed = {prefix + name for name in lists[what].split()} | replies
        unlisted = [n for n in group if n not in denied and n not in allowed]
        stale = sorted(allowed - set(group)) + sorted(allowed & denied)
        assert not unlisted, (f"{what}(s) neither refused by metadata_only.h nor allowed here: {unlisted}. "
                              "Decide which; an allowed one goes in metadata_only_allowed.txt.")
        assert not stale, f"allowed {what}(s) that are gone or refused: {stale}"
        print(f"{what}s: {len(set(group) & denied)} refused, {len(allowed)} allowed PASS")
    session_subs()
    served = [(f.name, n) for f in (ROOT / "src/server").glob("*.c") for n in lists["reply"].split()
              if re.search(rf"case\s+EFS_MSG_{n}\s*:", f.read_text(errors="replace"))]
    assert not served, f"listed as a reply but dispatched as a request: {served}"


if __name__ == "__main__":
    main()
