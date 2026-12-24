# 1.0.1 notes: how each fixed entry was shown (proposed wording)

Dec 24, 2026. A proposal; the wording of the notes is Mike's. Beside [the part 7 table](gate101-part7-table-20261224.md).
It replaces each entry's mark and its **[NOT RUN]** sentence. Nothing here has run on the final build.

## Rows where a small test is the proof on the final build

| Entry | Proposed words |
|---|---|
| K491, K511 | "small test, before the fix and on the final build" |
| K514 | "found by reading; small test on the final build" |
| K494, K498 | "shown on servers on Dec 23; small test on the final build" |

## Rows with a mounted cell

Use the first words when the line reaches its floor and passes, the second when it cannot reach its state on the gate's
hosts. A failed line gets neither: it is a red.

| Entry | Cell passed | Cell could not reach its state |
|---|---|---|
| K473, K474, K485, K482, K465, K518, K497, K470, K488, K484, K398, K387, K503, K520 | "mount test, before the fix and on the final build" | "mount test before the fix; small test on the final build" |
| K500 | "mount test with test hooks, before the fix and on the final build" | "mount test with test hooks before the fix; small test on the final build" |
| K501 | "small test before the fix; mount test on the final build" | "small test; the mounted test did not reach the state in 20 tries" |
| K508 | "mount test, before the fix and on the final build" | "mount test before the fix; not run on the final build (the test machine)" |
| K475 | "mount test before the fix; live test and take-over on separate servers on the final build" | "mount test before the fix; small test on the final build" |

K473 has landed; its entry takes the words of the first row when its two lines pass. K520's second part is not a fixed entry until it lands. K502's first half is inside K387's entry.

K501 (ruled, tech lead and fable): its units decide, so its words are the second column, whatever the mounted line reads.
