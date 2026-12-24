# Coordination notes, Dec 22 2026 (tech lead)

## Host-hold breach on fcstor003

- What: hunt-k427's first confirming arm (Xrdma1, K427) ran one RDMA client mount and its sampler load on fcstor003 after the tracker refused the hold; its command chain did not stop on the refused checkout.
- When (UTC, from its logs): mount from 15:43:30.4Z to 15:43:50.96Z, about 20 s; its members ran on node9900 (held), 15:43:23.3Z to 15:44:06.8Z.
- Whose hold was disturbed: fcstor003 was held for the tech lead's own K444 compare (activity cluster, title 'K005 fence cell', alternated make -i test devel against the K444 branch). Timings from that window are not usable; the compare's pass and fail lists stand only if both arms are equal outside it, else the affected arm is rerun (told to test-k293).
- Result discarded: Xrdma1 is not evidence; the confirming run was repeated on fcstor006 under a granted hold (Xrdma3, [K427](../k/K427.md)).
- Rule restated to the worker: every run chain starts `.claude/coord-scripts/checkout.sh ... && run`; a refused hold stops the chain.

## Checkout with another session's id on fstor007

- What: hunt-k075-k048's first `checkout.sh` call for its K378 work gave the tech lead's session id instead of its own. It then released the hold under that id, which was a stale one of the tech lead's, and took the host again within a minute. No run was disturbed. It reported this itself.
- Second checkout slip of the day, by a second session (the first is above).
- Cause in the script: `checkout.sh` takes the session id from the caller's first argument and did not check it.
- Change (tech lead, Dec 22): `checkout.sh` now stops with exit 2 before it calls the tracker when the id is a placeholder, or is a `local_` id that is not the calling session's own (`CLAUDE_CODE_HOST_SESSION_ID`). Checked against a stub: placeholder and foreign id refused, own short and full id and a plain label accepted. A plain label is not checked, and a direct call to the tracker's release address is not covered.

## Seven holds taken to probe for a free host

- What: test-k234 checked out fcstor003, 005, 006, 011, 012, 013 and fstor007 while looking for hosts for K113, and released all seven at once. It reported this itself. Whether any command ran on them is asked, not yet answered.
- Rule restated: read the tracker to see what is free; check out only the host about to be used.

## Mode change on efs1

- What: a setup command of fix-k423 ran chmod 755 on `/data1/efs` and `/data1/efs/runs` on efs1. The first failed (root owns it). `runs` shows mode 755; its mode before was not recorded, so whether it changed is not known.

## Merges on the user's yes (five branches)

- claude/fix-k443 36bacb774, claude/k42-cleanup-retry-cases c66bb4859, claude/verify-five-merged a2faee8b7, claude/k448-recipe-count 9ed0663bf, claude/k347-busy-paths 264165a40: devel 5081b61e2 to 997f84d73. Not pushed.

## Pushed

- devel pushed to origin on the user's yes: c089a79b6..7e7cbf3dd (fast-forward, 217 commits), after the A14 raft bench brief (a5247cf56) and the standing_cluster.sh driver merge (7e7cbf3dd).

## Removals on the user's yes

- ORCD home, `~/efs/src` (NFS, shared by the fcstor hosts; run from fcstor011 under an inspect hold), list `review-20261217/out/orcd-home-trees-20261221.tsv` (68 entries): 11 removed with edelete, 1.2 GB in all (3ecc1c370-tri; 5313b23f403b-, 6b35feacb728- and b228a57c34ce-k430-01a29a26; 5efa5bbaa585-, 65d80c3478ad- and 6d6392005b98-sol-space; 65d80c3478ad-sol-roadmap-pinned; c089a79b639a- and d56afb17e74d-sol-drive; c4d498d4c6f6-sol-drive-echo); 54 were already gone; 3 skipped: d003d9533405-standing-medium1-fcstor007, -fcstor008 and -fcstor009, which may be the standing cluster's source (not checked on those hosts).
- efs1: `/data1/efs/src/k234-net` (364 MB) removed by the tech lead with edelete (rc 0) after checking for processes, mounts and links into it; test-k234 had asked for the user's yes in its own chat and did not remove it. /data1 went from 84% to 82% used. The eight runs `/data1/efs/runs/k234-net-r1` to `r8` and the two build logs stay.
- Not done: the run directories of item 6 (no exact list yet), the fcstor005 mounts and the xefs2/xefs3 parts of item 7.
- Wave 1395: ORCD scratch is back on fcstor003-009 and fcstor011-013 (D177 updated). The three trees skipped earlier (d003d9533405-standing-medium1-fcstor007, -fcstor008, -fcstor009) are no longer in `~/efs/src`, seen from fcstor011, node9900 and node9901; this session did not remove them, and who did is not known. The release-note limits (18 rows, 00c95c2aa) are with fable for reading.
- Removed on the user's yes (typed to the coordinator, Dec 22): on efs1 eight directories under `/data1/efs` with edelete, all gone, `/data1` from 84% to 75% used: `src/3c0131a3c-k449p`, `src/3c0131a3c-k449f`, `runs/k449`, `src/e0b0b5a40-k234`, `src/0f31e2fc1-k432`, `src/0fedfb93b-k432`, `src/b22bf4761-k432`, `src/b46c53308-k432`. Each was checked first: no mount, no open file, no process.
- Removed on the same yes: 184 of the 197 exact paths of `review-20261217/out/retained-4460-remove-6b.tsv` (sha256 c34b86df6e89; tracker #675), 965.4 GiB allocated: fcstor003 14 (292.9 GiB), fcstor006 11 (292.9 GiB), fcstor007 11 (292.9 GiB), fcstor008 2 (64.8 GiB), fcstor011 40 (1.1 GiB), fcstor012 39 (1.1 GiB), fcstor013 39 (1.1 GiB), fstor007 27 (0.0 GiB), node9900 1 (18.4 GiB). Every path was checked again just before (owner, no link, not mounted, no open file); nothing was skipped and nothing failed. The log paths stay. fcstor004's 13 paths wait: that host is held alone for a performance run.
- Wave 1411: claude/guard-destructive-scripts aed560fc2 merged as 0bbe6bd53 on the user's yes, not pushed. The cluster scripts in tests/ refuse to run unless EFS_EXCLUSIVE_HOSTS names every host they act on.
- Wave 1425: the 13 paths on fcstor004 that waited for the host are removed on the same yes (64.1 GiB). The list is finished: 197 of 197 exact paths, 1,029.5 GiB, none skipped or failed.
- Wave 1425: efs4's root disk was repaired on the user's word in that session (damaged image kept) and the machine ran; the user then chose a fresh install (typed to the coordinator, Dec 22). The repaired image is kept under another name, the two data volumes are not touched.

- Removed on node9901 on the user's yes (Dec 22): the four paths of release gate part 2, `/home/erbmi1/orcd/scratch/efs/gp2-708-sol-drive`, `/data1/efs/runs/gp2-708`, `/data1/efs/mounts/gp2-708`, `/data1/efs/logs/45738e44f047-sol-drive/gp2-708`, about 9.5 GB. Checked first: no process, open file or mount used them. Their summary is on devel (merge 1b9b31785).

## K310: 52 old paths, approved by the user (wave 1479)

The user approved the permanent deletion in the tech lead's session, once the corrected evidence page (b3c3ef995) was on devel; it landed in wave 1476. List: 52 exact paths, 605.1 GiB. Each path is checked again right before its removal: owner, no link, no mount, no process.

- fcstor004: 10 of 10 removed, 69,698,211,840 bytes, none skipped.
- fcstor003: 41 of 41 removed, 579,972,526,080 bytes, none skipped; started by itself after the K264 measurement gave the host back. A second look found none of the 41 paths.
- Shared ORCD home (1 source tree): unused on 12 hosts; waits for the same check on fcstor013, which refuses sessions at the moment.

## Sanitizer baseline (Astra, wave 1486)

`tests/sanitizer_check.sh` unchanged at `0082648bb`, building its own tree. ASan on fcstor006: 149 of 149 PASS in 979 s. TSan on node9901: 137 PASS, `tsan_tsd_destructor` NOTRUN, 1,235 s. `session_latch` counts only once its repair (`61a341d26`) is on devel. This is the before-figure for the next full sweep.

## Astra's hand-over (wave 1488, D185)

Received from fable: kept host paths, every checkout and ref, and the hashes of the local outputs (outside Git, `review-20261217/in/astra-handover/`). Nothing on a host is removed; a list with exact paths goes to the user later, after a look at which paths still exist. One run is still going: the M2 matrix on fcstor009, whose stores `/data1/{12,13,14}/m2-sol-meta-4227` stay.

What is not on devel, and where it goes:

- The D173 bundle `9bde99eae`: the metadata session's input.
- The K456 bundle `d263e377b`: the input of `claude/fix-k456`, reviewed there.
- The measurement scripts: `claude/astra-scripts-675` at `d242cf857`, waiting for the user's yes.
- The sanitizer sweep tool `0082648bb` (+235/-57 lines): not taken. The baseline of today ran with the existing `tests/sanitizer_check.sh`; the bundle is kept.
- The K457 bundle `50039ce8f`: superseded by the merged fix.
- T1, first part with a test file (thread 694): input for T1 when `write.c` is free.
- The metadata-only phases and GETCHUNKS patches (thread 692), the M4 checkpoint `5699fb121` and the M2 checkout `eb916bf7e`: input for the metadata optimization, which comes after the full store (D184).
- The A11-COPY trace: its trace is not valid on a mixed layout; not used.

Copies made by fable (wave 1490), nine files in `review-20261217/in/`, every bundle verified, hashes equal to Astra's list where it has them: T1 `5bc44fb7b` and its later test file; the metadata-only phases `20144bd11`, the later test file and two patches; M4 `5699fb121`; M2 `eb916bf7e` and `6b35feacb`, the second probably the build of the running matrix.

## Dec 23, evening (waves 1888 and 1889)

- Merged on the user's word "Yes, merge it": Astra's page of 360 operator messages. Deleted on "Yes, delete them": seven old branches (a bundle keeps them).
- Hosts: `make -i test` and the full sanitizer lists contain tests that mount. The coordinator had named fcstor007 to fcstor012 for them, which are servers only (D114, D117). Mounts happened on fcstor007, fcstor008 and fcstor009; none was left open. The results stay valid; such runs go to fcstor003 to 006, fstor007, node9900 and node9901.
- The release gate's scripts are on `claude/gate101`: part 6 is split into five, part 7 waits for one command for each row from the owners. The K508 cell needs the VM efs4.

## Dec 23, late evening (wave 1901)

- The user, typed here: "yes to all four": K531's fix into 1.0.1, K489 to 1.2, K501's smaller fix into 1.0.1, and the merge of coord/land-next b7029ebb11 (no push). The merge is a fast-forward from f0aa06f2bd.
- Astra's pages with it: [reference](d5-reference.md), [scaling](d2-scaling.md), [TCP beside RDMA](d6-transport.md). RDMA beside TCP, one mount, three pairs: reads faster by 70 and 89 %, writes with fsync slower by 22 to 23 %. Each phase took under a second, so this is a direction and no size; for the 1.1 track.
- The one failure of `tests/test_put_retry_budget.py` came from K489's trial tree. On K387's joined tree 113 of 113 runs pass on the Mac.
