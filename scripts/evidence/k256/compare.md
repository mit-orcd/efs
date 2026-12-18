# K256 offline comparison

Run `python3 scripts/evidence/k256/compare.py ROOT APPROVED_SHA256` on a
locally staged copy. Exit 0 means split median divided by together median
is at most 6/5. Exit 1 means above threshold. Exit 2 withholds credit.
The validator never launches or retrieves anything.

## Required producer extensions

The existing launcher shares member 1 with the client. Do not use it.
create_rate.py:42–49,87–119 omits worker receipts, rounds files/s and
seconds and reports the inverse ratio. apply_wait.py:32–51 excludes moved
leaders and rounds the result. Neither proves log completeness or provenance.
Existing JSONL alone cannot qualify.

Use test_compare.py fixture() as the executable format example. Require an
independent coordinator to approve the receipt digest for this specific
campaign after checking tracker assignments, exclusive role coverage over
the entire run, approved shared scratch, binary provenance, command settings
and complete log collection through stop. Never derive the trusted pin from
the submitted bundle. An offline digest verifies binding, not authenticity,
host eligibility at execution time or freshness of an entire replay.

- ROOT/receipt.json pins a unique campaign ID, c4 commit and SHA256s for the
  three binaries, ordered members, one distinct client, campaign-wide booking
  IDs and roles, and common load (threads per mount, mounts, seconds).
- ROOT/rows.jsonl contains exactly twelve UTF-8 objects. Keep the producer
  run, arm, asked, leaders, mount_members, build, net, files_per_s and took.
  Add the pinned configuration, client device, elapsed_ns from monotonic
  start through joins and one zero-based worker ID with successful full
  writes and closes (ok) and file count per worker. Use the same clock
  interval for display fields. Use the relative staging directory
  CAMPAIGN-ARMNUMBER as logs. Preserve original rows separately.
- Each receipt samples entry keyed by that directory binds the SHA256 of
  the staged JSON line excluding its newline and three ordered log receipts
  (run_id, member, host, fresh, complete, sha256). Stage n1.log through
  n3.log there. Require one explicit efsd RDMA startup on mlx5_0 per log
  (src/common/rdma.c:650) and distinct content across all 36 logs.
  Hash original bytes including any timestamp. Accept the installed UTC
  prefix YYYY-MM-DDTHH:MM:SS.mmmZ followed by one space or the bare startup
  line (EFS_LOG_TS=0). See src/server/efsd.c:1013,1026, src/common/log_ts.c:42,147
  and node.sh:16. Format alone cannot establish log age or clock accuracy.
  Identical bytes conservatively withhold credit even if independently generated.

## Reproduction

Base 31a84a6a78ad03d67b41deed4dddf412cd9062dd, Darwin arm64, Python 3.15.2.
Run `python3 scripts/evidence/k256/test_compare.py`. Two tests passed.
The actual apply_wait summary displayed 1.2 for 9601/8000. The validator
failed that sample and ratio 2, passed exactly 6/5 and the unequal median
control, and withheld all 19 original incomplete or contradictory bundles.
Synthetic evidence only. Separate-client launcher, producer extensions,
bookings, approved receipts and live qualification remain outstanding.


## Timestamp correction (v2)

The first validator rejected the default installed prefix. In a temporary
directory with scripts/evidence/k256 on PYTHONPATH, running the reviewer
reference /private/tmp/astra256.q8duvN/scripts/evidence/k256/check_stamp.py
gave 6/5 then a transport error before correction, and 6/5 twice after.
The durable stamp-mixed control changes only demo-split5/n3.log by adding
2026-12-17T05:15:22.703Z and one space and rebinding both hashes.
Mixed and all 36 stamped passed at 6/5. Nine additional cases withheld
for duplicate startup, wrong device, auto mode, wrong precision, impossible
date, wrong zone, extra space, extra suffix or stale log hash. Total 34 CLI
cases (4 pass, 2 over threshold, 28 withheld) plus the summary test.
