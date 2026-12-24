# Alpha 1.0.1 release notes: sentences checked against their rows (Dec 24, 2026)

Purpose: fable's check of [the draft](../../release-notes/alpha-1.0.1.md). Checked on devel 2612fb06cf; no test or host run
for this page, so "holds" means the row or page records it. Three read-only helpers read the rows; the author re-read the lines
behind the larger corrections only. A table line may cover several sentences of one entry.
Paths: `K<n>:line` is `docs/status/k/K<n>.md`; `compat` is `docs/status/2026-12/compat-1.0-to-1.0.1-20261223.md`.

## Header and upgrade

| Sentence | Source line | Holds or corrected |
|---|---|---|
| Draft, nothing published, Mike decides | 2026-12/alpha-1.0.1-freeze-20261223.md | holds; head moved to 2612fb06cf |
| Printed lines and crash take-over builds | compat:12, 191, 359-364 | corrected: separate-host run added |
| Stores stay; no rolling upgrade | compat:7-8, 25, 195 | holds |
| Steps 1 to 5 | scripts/client.sh and server.sh usage; compat:8, 208 | holds |
| NOT RUN on final build, separate hosts or RDMA | compat:347-364, 381 | corrected: separate hosts over TCP were run |
| Files of a dead mount answer EIO; 1.0 too | compat:43-46 | holds |
| Find the session and fence it; status=0 | failure-routes.md:93; efs_mgmt.c:2315-2327 (source) | holds |
| What the dead mount had not stored is lost | compat:12, 41, 362 | corrected: "in that test" |
| Every mix refused; new mounts fail; printed line | compat:195-239 | holds |
| NOT RUN since K398 and K387 changed the lines | compat:363-364 | holds |
| 1.0 server address: only the "Could not discover" line | protocol.c:875 | corrected: 1.0.1 prints the reason too (by source) |
| status shows DOWN, no word of version | compat:242-244; protocol.c:875 | corrected: that was an earlier build |
| Status line text | protocol.c:939 | corrected: "efs: " prefix |
| Forgotten server: efsd started, exits 0; stop, install, start | compat:176, 248-254, 311-312 | holds |
| 1.0 mount fails; only error line | compat:204-218, 302-305 | corrected: client.sh adds its own line |
| Server log line, with K398 | protocol.c:965-976; K398:25 | corrected: names the mount address |
| 1.0.1 mount on 1.0 servers; K523 | compat:230-232, 286; K523:20-24 | corrected: K523 belongs to the 1.0 mount |
| df no longer counts the reserve | compat:106-107; K443:25 | holds |
| Going back to 1.0 is not promised | compat:20, 122 | corrected: marked as open for Mike |
| Power loss and host failure not tested | compat:48, 162 | holds |

## Fixed: wrong or old bytes

| Sentence | Source line | Holds or corrected |
|---|---|---|
| The three labels | K500:43; K501:23; K511:25 | corrected: "shown", not "found" |
| K474: 33 small writes, zeros; now kept | K474:13, 19, 23, 57 | corrected: separate places; no general promise |
| K508: zeros after a failed write; L101 | K508:14, 39-54, 73; alpha-1.0:159 | corrected: what the mount showed, and with which faults |
| K508: each byte old or new; NOT RUN | K508:15, 26; k508-fix-20261223:28-31; k508-gate-cell:141-144 | corrected: forced-fault case with the fix only in a small test |
| K500: old bytes after close() | K500:43, 57, 61 | corrected: the mount showed lost saved bytes, with hooks |
| K501: lost answer; "narrow" case | K501:26, 28; k501-101-landing:10-20 | corrected: lost answer is not fixed; "narrow" dropped |
| K485: previous version | K485:19, 23, 67; k485-second-cause:191-193 | holds |
| K482: zeros for up to 100 ms | K482:1, 19, 23, 40 | holds |
| K511: lost bytes forgotten | K511:14, 15, 20, 24, 25 | corrected: the condition; units only |

## Fixed: calls that failed

| Sentence | Source line | Holds or corrected |
|---|---|---|
| K514: EIO between two mounts | K514:20, 24-26 | corrected: "could"; no mounted run; NOT RUN |
| K465: open() EIO after 16 tries | K465:13, 19, 42; k465-gates:17-18 | corrected: lowered limit; 60 s seen |
| K518: EBUSY after 1 s | K518:20, 31-32; lookup.c:581 | corrected: truncate() waits 8 s |
| K497: empty data directory | K497:1, 19, 26-30 | corrected: the first server |
| K470: EBUSY from open(); truncate() after 8 s | K470:19, 23; K510:1 | corrected: K510 is EIO, also O_TRUNC |
| K491: dropped write | K491:23, 29, 35-36 | corrected: small test; bytes kept |
| K473: read() EIO (not landed) | K473:38, 50; branch page k473-fix | corrected: same mount; only a writer with pauses was run |
| K520: unlock refused (not landed) | K520:12, 24-36 | corrected: holder on the same mount; flock() |

## Fixed: servers

| Sentence | Source line | Holds or corrected |
|---|---|---|
| K475: hung drive, status | K475:3, 19, 33, 40; tests/live/k475_silent_live.py:189-209 | corrected: held log write; row still VERIFY |
| K488: stat() 14 s with a frozen server | K488:1, 19, 23, 27 | holds |
| K494: empty storage starts as the same server | K494:1, 19, 27, 30, 34-37; efsd.c:1642-1650 | corrected: metadata disk survived; names directories; no reboot |
| K498: first server on an empty directory | K498:15, 24, 32, 40-58 | corrected: small test and one logged run; NOT RUN |
| K503: memory while saving metadata | K503:13, 31, 64, 135-152 | corrected: label mount test (memory rise seen there), NOT RUN |

## Connections and inode numbers

| Sentence | Source line | Holds or corrected |
|---|---|---|
| K387: EIO at the limit, two of three | K387:19, 23, 28; k387-landing-gate | corrected: figures, three runs, the case that still fails |
| K484: mount fails at once, "advising an upgrade" | K484:23-26, 32; main.c:717 | corrected: no refused mount printed the advice |
| K398: old inode numbers, "nothing was seen" | K398:25, 39-42, 57 | corrected: shown on mounts; old server refused too |

## Limits

| Sentence | Source line | Holds or corrected |
|---|---|---|
| 4,096 connections; 64 mounts; reconnect times | K480:11; K502:19, 23, 32; landing gate | corrected: calculated; no bound; fewer new mounts get in |
| K519: full server called DOWN | K519:20; main.c:717, 911 | corrected: a new mount now names the limit |
| K516: slow drive fills connections | K516:20 | corrected: advice marked untested |
| 17 or more waiting locks; unlock sentence | K520:20, 28-36 | corrected: fcntl() counts too; free file blocked |
| K527: two uploads; 1.0 has it wider | K527:5, 20, 28; D200; k527-design:23-65 | corrected: plain When; choice A or B added |
| K522: rewinddir() | K522:20 | holds |
| K524: two copies after a restart | K524:14, 20 | holds |
| K525: one read() EIO | K525:20, 25 | corrected: not seen on a mount |
| K529: uploads stay blocked | K529:14, 20 | holds |
| K512: lost bytes not marked | K512:1, 14, 20, 26 | corrected: the missing condition; advice untested |
| K489: EIO only after minutes | K489:1, 19, 23, 50 | corrected: 81 s to 6 minutes, write() too |
| K531 A: rewrite without pause | K531:20, 29; alpha-1.0:162 (L104) | corrected: development build; exit code step |
| K531 B: the fix | K531:24, 37, 41; D201; k531-bound-cost:4-5, 46 | corrected: NOT RUN; "rarer" removed; cost added |
| K535: two starts | K535:1, 20 | corrected: "at the same moment" |
| SQLite WAL mode | 2026-12/astra-e-e6.md:34-35; using/alpha-1.0-posix.md:132 | holds |
| Not in 1.0.1 | row State lines; freeze page:30-37 | corrected: K526 added |
| What was tested: the release gate, NOT RUN | freeze page, gate section | holds |

## Not supported as asked

- K531: "known from the code and was not seen": no line found. The notes say "known and is not fixed".
- K527 with K531 alone: "more often" is not counted; the design page says more chances. The notes say that.
- K503: "(small test)" would understate: the memory rise was seen in a mounted snapshot test.
- K489: 3.5 to 6 minutes is one run set; the row's header gives from 81 s. The notes say 81 s to 6 minutes.

## Not checked

K508 branch-only pages; most test sources; K387 dispositions beyond those with figures or limits; `gate.sh`.

## Second pass, devel 196b13c64f

The rows named by the notes that changed since 2612fb06cf, and every number in the notes searched for in its row (all
found, except those of the upgrade steps and the K531 fragment figures, which are in
[the cost page](k531-bound-cost-20261223.md), mib cell). No test or host run.

| Sentence | Source line | Holds or corrected |
|---|---|---|
| K520: unlock refused | K520 State lines, wave 1922 | corrected: landed, so moved above K473's mark; NOT RUN added (the row owes the gate run) |
| K520: the 17th flock() gets EAGAIN | K520 Owed | holds |
| K473: a writer that never pauses was not run | K473 wave 1920 | corrected: "with the fix"; the first tests on devel used one (claude/k473-eio-hunt, k473_load.c) |
| K527: small test, not seen on a mount | K527 Blocks alpha note | holds |
| K531 A and B | K531 waves 1916, 1924 | holds: the dropped forms are in no sentence |
| K475, K489, K512 | rows, waves 1917 to 1925 | holds |

Not in the notes, for the writer to decide: [K537](../k/K537.md) case 2 (`--stop` under a second mount on the same path
stops the hidden mount).
