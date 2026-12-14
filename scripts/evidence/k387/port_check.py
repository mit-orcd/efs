#!/usr/bin/env python3
"""K387 M3 scratch: the member port refuses a client's declaration. Run at the root of a tree built from
member_listener.py listener: EFS_STORE_ROOT=<dir> TMPDIR=<dir> EFS_EVIDENCE_PORTS=21000-21099 python3 port_check.py
Expect: client port rc 0, member port rc 1, and the member's 'refused a declaration' line."""
import os, sys, tempfile
from pathlib import Path

sys.path.insert(0, "tests")
import k33_daemons as k  # noqa: E402

c = k.Cluster(Path(tempfile.mkdtemp(dir=os.environ["TMPDIR"])), "c", (1,), dict(os.environ, EFS_TRANSPORT="tcp"))
try:
    c.start(1, join=None, quota="1G")
    for name, port, want in (("client port", c.ports[1], 0), ("member port", c.ports[1] + 5000, 1)):
        rc, out = k.mgmt(c.env, "raft-status", f"127.0.0.1:{port}")
        print(name, "rc", rc, out.strip().splitlines()[0][:100] if out.strip() else "")
        assert rc == want, (name, rc)
    lines = [x for x in c.log(1).splitlines() if "k387 member" in x]
    print("\n".join(lines))
    assert any("refused a declaration" in x for x in lines)
finally:
    c.stop_all()
