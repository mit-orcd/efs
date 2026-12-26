# The commit-slow writes: PUT admissions sent one at a time (Dec 25)

## Rule for the switch runs, written before the first one

Candidate: `admit_batched` (`src/client/put_ticket_owner.c`) sends a lone ticket outside the sender role, so later
tickets find nobody in flight to queue behind and go alone too. Switch (`scripts/evidence/commit-slow/switch.patch`,
measurement only): `EFS_SW_ADMIT=single` never batches; `hold` keeps the sender role while a lone ticket is sent; unset
is devel. 5 runs each, one binary, aged 60 s, fcstor004 held alone, 512 MiB write+`fsync`.
**Named** if (a) every `single` run has over 900 entries in both groups, (b) no `hold` run has over 200 single
admissions in a group, and (c) the `single` median rate is at most 0.9 of the `hold` median. (a) and (b) without (c): the
extra commits come from here but are not what makes the write slow.
