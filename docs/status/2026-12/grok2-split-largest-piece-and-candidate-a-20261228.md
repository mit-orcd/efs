# grok-2 #647: largest-piece split study and candidate A (A11 candidate A, grok-2/a11-candA-647)

Historical record written by Grok on December 28, 2026 from kept run data; not rerun. Source: posts kept on the Mac under `/Users/mike/grok2-split/` (removed after this page was committed)
(post647.txt, candA/post/entry_final.txt, candA/post/rev2_647.json, candA/hw5/post647_hw5.json) and in
`/Users/mike/git/efs-bundles/grok-evidence-20261219/mac/grok2-split/orcd/report647.txt`. Belongs to K339.
Already committed: K339 wave 1180 records the six-line dcache_patch arm (lone 64 KiB writer 217.6 to
657.8 MiB/s, copy 130.1 to 102.7). The VM/ORCD split runs and the candidate A hardware result below were
not found in committed efs docs (searched for #3025, 0.0461, 181.7, 680.6, #3168).

## 1. Largest-piece waiting-site split (post647.txt, #3025, #3029)
VM cluster local-mini-xefs2 (xefs4-6, TCP), client diag 7255fc82bc37, 1 GiB per arm, 64 KiB, 1 pair each,
4/4 verified. Copy arm rate GiB/s: plain 0.0461, largest 0.0171 (-62.83%). Local arm: plain 0.0749,
largest 0.0401 (-46.48%). pwrite calls >=30 ms, copy arm: plain 68 (4267 ms), largest 416 (24882 ms).
AMD reproduction (#3028/#3029): 5/5 pairs lost 55-76%, median -69.6%.

## 2. Stall naming on physical ORCD (orcd/report647.txt, #3043, #3046)
fcstor003 client + fcstor010-012 members, copy arm, 1 pair, 1 GiB, 64 KiB, TCP. Plain 0.1089 GiB/s (9.18 s)
vs largest 0.0659 GiB/s (15.17 s), -39.5%. Write sum 1.91 -> 5.80 s; read sum 7.08 -> 9.27 s. Write-role
publication-slot cond wait write.c:1555: plain 223 waits 1067 ms, largest 999 waits 4978 ms.

## 3. Candidate A entry tests on VM local-mini-aefs2 (candA/post/entry_final.txt, rev2_647.json)
Branch grok-2/a11-candA-647: candidate A defers a background REPORT of an inode while it has landed
unreported chunks (<64) and a write is active. Rev2 91d4e7f48 binds trigger (1) to the kick at the close of
the last PUT window. Entry tests ten times on 91d4e7f48: all 110 runs PASS. Replay of the revised rule on
Stage 2 copy traces: 131-133 chunk REPORTs per GiB vs largest-piece 978-1019.

## 4. Candidate A hardware, five pairs (candA/hw5/post647_hw5.json, #3168)
fcstor004 client, fcstor007-009 members, TCP, plain builds, arms alternating, 5 rounds, all cells verified.

| Shape | plain | largest | A | chunk REPORTs/GiB plain / largest / A |
| --- | ---: | ---: | ---: | --- |
| lone writer, MiB/s | 181.5 [176.8,198.2] | 176.3 [161.6,190.3] | 181.7 [164.0,196.5] | 100 / 101 / 99 |
| read-along | 184.3 [172.9,190.5] | 185.5 [182.1,192.1] | 182.0 [178.2,195.5] | 102 / 102 / 100 |
| copy | 116.6 [111.1,120.2] | 116.1 [114.3,116.7] | 118.4 [113.8,125.1] | 140 / 152 / 126 |
| dd 1 MiB 8 GiB | 680.5 [653.3,686.5] | 680.6 [656.0,700.9] | 680.6 [661.4,692.2] | 36.5 / 37.8 / 35.5 |

Verdict posted: PASS. copy A +1.5% vs plain; dd A +0.0%; lone writer A +3.1% vs largest; read-along A
-1.9% vs largest (-1.2% vs plain). Plain-build largest-piece showed no Stage 2 lone-writer gain (176 vs
plain 181; Stage 2 diag largest 550). Instrumented A, 5 copy runs: trigger (1) fired 0 times each run,
trigger (2) fired 1, 9, 9, 6, 10 times. Builds: plain 1c52ade33, largest 1cbc9efb6, A 91d4e7f48.
