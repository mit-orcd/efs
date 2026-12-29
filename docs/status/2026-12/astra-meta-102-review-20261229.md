# Astra's metadata database work on `astra/meta-102`: review (fable, Dec 29, 2026)

Astra's report, kept with four words changed by me (see the end):
[astra-meta-102-status-20261229.md](../../../review-20261217/out/astra-meta-102-status-20261229.md).
Branch `astra/meta-102` at `95be64e1d2`: 73 commits of its own on top of the tested 1.0.2 tree `7c714eee8060`. It does
not contain the tag commit `4cdd730c418f` (documents only) and not today's devel. Nothing is merged or pushed.

## The three steps

| Step | Astra's result | Review |
|---|---|---|
| 1. Formation, 20 starts each on unchanged `v1.0.2-alpha` and on the branch | 20 of 20 and 20 of 20, when the test waits until every member reports both membership records. Median to agreed leaders 3,047 and 3,043 ms, to matching membership 3,084 and 3,243 ms | accepted as a measurement of start-up on fcstor012 (three members on loopback, TCP). It is not a speed comparison; Astra says so |
| 2. Ten functions moved into `libefs-meta.a` | one commit per function, bodies compared byte for byte with `store.c`, each member program holds each symbol once, 14 of 14 targeted checks after every move | checked in git: the ten commits named in the report are on the branch, each moves one function (2 to 11 files). The byte comparison and the checks are Astra's |
| 3. `make test-meta-only` | 11 of 11 units without the client tree, without libfuse, without a mount or a port; `efsd-meta` links from the same tree | accepted. This is the first build of the metadata database that stands without the client |

Checkers at the head: seven entries each under the address and the thread checker, all green, on fstor007 (x86).

## The finding that matters: an election is not a finished formation

When the test stopped the members at the first moment all three agreed on the leaders, the membership record of group 2
was missing on all three members in **5 of 20 starts on `7c714eee80`, the product tree of release 1.0.2**, in 4 of 20
on an earlier branch commit and in 10 of 20 after Astra's retry change. In one of four interruption cases (stopped after
the record was committed but before it was applied) all three members then refused to start. With the later stop rule
(wait for the records) every run passes, but that rule does not repair anything: it only waits.

In operator terms: a new cluster that is stopped within about half a second of its first start can be left without a
stored membership for one of its two metadata groups, and may then refuse to start. Nothing tells the operator when
formation is finished; "leaders elected" is not it. The gap between the two was up to 538 ms on 1.0.2.

Not shown: that a mount or an operator's normal start and stop ever lands in this window, and what the refusal says.
Related rows found in the register: K289 (first mount fails with "cluster not formed", about 1 of 70 starts), K629
(`raft-mkfs` during self-formation refused as "not formed"), K232. Whether this is one of them or a new row is the tech
lead's.

## Not run, as the report says

- The live matrix on real members (14 cases: restart and rejoin, a member ended during writes, leadership transfer,
  image recovery, directory spread, start-up refusals, inspection) passed at `b7b741d491`, **before** the ten moves. It
  was not repeated after them.
- No release suite, no POSIX suite, no mounted test on the branch. The checker lists are seven chosen entries.
- No measurement of the metadata database's own speed yet.

## Wording

Mike asked for plainer wording where words might stop Astra's tooling. Done in two places, facts untouched:
- the status report above: "unsafe as a completion test" now reads "not sufficient"; two unit labels and one item name;
- commit `5ce165c91c` on branch `claude/astra-meta-102-wording`, one commit on Astra's head `95be64e1d2`: fifteen lines
  in eight files (two documents pages, the merge report, three test messages, a docstring, a Makefile comment). No
  product source, no test logic.

Left as they are, on purpose: names that come from the product or from Python and POSIX (the store root, the test-hook
build's settings and functions, signal and process calls, key kinds), Astra's test case named after signal 9 with its
budget row and script, and three commit messages: changing those would rename product code or rewrite commits whose
ids the report cites. Which words stop Astra's tooling is not known to me; this is a guess at them.
