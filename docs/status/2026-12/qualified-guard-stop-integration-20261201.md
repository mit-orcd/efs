# Qualified guard and stop-admission integration candidate

Base devel9305a129fd39afa9761511193aceae1e01f21c4a. This owned branch ports only the reviewed product/test deltas from c62d0f972b20dfd0be683408bc36aedcdc5458e8 and8c46c00abbde4e0b88af73d5b98ab606d49e541c; no diagnostic/profiler source, merge or runtime release. Both patches apply cleanly. Newer append/protocol10/ticket/POSIX-lock work remains exact base bytes. Purpose is the observed deleting-store guard refusal and independently proven quiesce-check→blocking-admission race; neither correction establishes the mtime timeout cause or repair.

Guard uses a bounded Linux O_PATH walk, exact root pinning, allocated blocks, max-observed inode ledger and directory traversal on every occurrence; fail closed on unknown errors/deadlines. Runtime SHAa9385800ec4b2bfc9aab1d8a9f9365c3d615bdf047c4429bf88558a4f1001bc6, testSHAa154b41b64300cf85cd99dc391ce16eca3afc773102a52726741c51e93675a3c. Stop admission refuses tryrdlock failure and retains the post-acquire quiesce check, eliminating the deterministic reader-behind-held-writer race without waiting through unmount. HeaderSHA86e94d9dfad17b3c63872f50e7e5dae56054a2619d0ef1eaa82f6fedbb757875, testSHA26c7c858f53d7f53160e8ccd399baab32704e56f9833c037a4ce0c091623603c.

## Targeted local checks and carried evidence

Run from this candidate root:

- python3 tests/test_soak_store_usage.py and python3 -O tests/test_soak_store_usage.py:18tests eachPASS on Darwin; explicit O_PATH model, not new nativeLinux proof.
- cc -std=c11 -D_DARWIN_C_SOURCE -O2 -Wall -Wextra -Werror -Iinclude -Isrc/client -pthread tests/test_stop_control.c -o /tmp/efs-guard-stop-9305-native-20261201: compilePASS on localClang. Initial invocation omitted-Isrc/client and failed include lookup; corrected command above preserved separately.
- Run the binary with10s outer timeout: local exit-6/assert at !efs_stop_start(mount,drain), testline183, before admission cases. No errno was captured; cause UNKNOWN, not a proven source regression. Retained failed fixture /var/folders/__/gqz6xzln2ts0zbbbqvjchr2c0000gn/T/efs-control-test-QH0hH8. No retry/cleanup or invented localruntimePASS.

Previously independently qualified Linux source-bound guard18normal/-O and oldFAIL/newPASS allocated-block comparison, stop oldFAIL/newPASS/native/client-stopmock/TSan receipts remain unchanged evidence for exact source, not a newly run9305 product qualification. Both test files and tmpdir dependencies match those qualified inputs exactly (test_tmpdirSHA3a4156d7..., include tmpdir6d55d09b...). Current portable regression sources are included; no private capture is needed to rerun them. External task evidence/audit root: /Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/windows-mtime-fix-20261130; raw output stays outsideGit. The integration source hash map is retained there under integration-guard-stop-9305/source-bindings.json.

## Open gates and ownership

No Linuxhost/network, sourcearchive/build/liveFUSE/Windows cases or canonical merge performed for this candidate. Future final-candidate qualification needs concrete integrated-source normal build and affected native checks, real Linux lifecycle/cleanstop and original mtime/full601 deadlines; diagnostic/profiling source is not included. Preserve original historicalFAILs/globaltraceINCONCLUSIVE. Refresh graph/source manifests on the eventual reviewed integration graph, not canonical dirtywork; no graph/runtime equivalence is claimed here.

Owned checkout work/windows-mtime-fix-20261130/efs-guard-stop-9305, branch agent/windows-guard-stop-9305-20261201; shared object alternate references local canonical read-only objects. Keep it until root review/merge decision, along with the localfailed fixture and /tmp nativebinary. No cleanup release. Risks: conservative guard accounting may overcount churn; admission refusal is intentional during DRAIN; neither changes durability/authority or relaxes a deadline. Later upstream code changes require concrete integrated-source review and gates rather than assuming old evidence qualifies arbitrary devel.
