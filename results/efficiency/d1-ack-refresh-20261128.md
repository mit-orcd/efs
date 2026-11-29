# D1 ACK refresh duplication removal

PASS local semantic checks for D1; full Linux/SAN gates NOTRUN here. This is
maintenance duplication removal, with no performance claim or baseline defect.
Tested implementation commit: `67537e493e51c9fa6c97c7cbede3e80b9c0ae327`,
based on `199f48cd0b28ff02355fcb9e4519aca3c6ee5676`. Tests compile extracted
production C using Apple clang 21.0.0 on Darwin arm64. No daemon, cluster,
transport, buffered/direct I/O, quota, or runtime feature configuration applies;
the deterministic fixture uses two in-memory EFS_OPID_INFLIGHT arrays and no
threads beyond the production mutex. No binary release was built.

The helper takes the selected window; distinct namespace and blocking-WAIT
entrypoints remain. Lock scope, ownership/minimum conditions, monotonic ACK,
no self-ACK, full UUID comparison and session epoch checks are preserved.
Existing extraction fixtures include the new helper. The new Makefile/catalogue
row uses a provisional five-second local budget pending host measurement.

From the repository root, with Python 3, a C compiler and normal project headers:

```
python3 tests/test_opid_refresh_ack.py
python3 tests/test_opid_refresh_ack.py --mutants
python3 tests/test_create_request.py
python3 tests/test_lease_request.py
python3 tests/test_u4_wait_owner.py
python3 tests/test_opid_admission.py
python3 tests/test_make_test_recipe.py
make docs-check
git diff --check
```

All commands above PASS locally. The ACK test also passed against the unchanged
baseline duplicated functions before refactoring. To repeat the baseline check:

```
git show 199f48cd0b28ff02355fcb9e4519aca3c6ee5676:src/client/inode_rpc.c > /tmp/d1-baseline.c
EFS_ACK_SOURCE=/tmp/d1-baseline.c python3 tests/test_opid_refresh_ack.py
rm /tmp/d1-baseline.c
```

The fixture tests both windows, operation absent from its own window despite
presence in the other, different minima, released minimum advancement, older
ACK preservation, never ACKing self, immutable identity, foreign UUID/epoch,
invalid identity and NULL. `--mutants` compiles crossed-WAIT-window and missing
UUID-guard variants; both are KILLED by runtime semantic assertions, not compiler
errors. Fixtures run once, without timed workload or concurrency; temporary
source/binaries are automatically removed. No raw evidence is committed.

`python3 tests/test_create_retry_ack.py` could not link: this clone has no
`libefs.a`; its native command also requires Linux libibverbs. Its extraction
list was minimally updated, but that test remains NOTRUN here. Full native
Linux, sanitizers, canonical graph regeneration/validation, remote gates and
merge are owned by the integration task.

Follow-up harness integration tested commit
`34498675767b6d1005632d9b68817cc6f8754f35`: the new test now honors
`sanitize_env.cflags`, `wrap`, scaled `timeout`, and shell-split `CC`.
Both `python3 tests/test_opid_refresh_ack.py --mutants` and
`EFS_TEST_SANITIZE=1 python3 tests/test_opid_refresh_ack.py --mutants` PASS on
this Darwin/clang host, including both runtime assertion mutant kills.
This local ASan/UBSan result does not replace the full Linux/SAN gate.

Combined-source qualification and reproduction at
`f01db61654a60542b88ac21a830b2907fb656647` are recorded in the
[four-finding integration review](../../docs/evidence/2026-11-28-efficiency-review.md). The historical local verdict
and source identity above remain unchanged.
