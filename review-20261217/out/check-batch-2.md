# CHECK rows, batch 2 of 5: plan test bodies against the Owed line

Source only. Read at devel `8d54b39d2`. Plan group G (tcp, 3 members, 30 min, `make test-all`) per `scripts/candidate_groups.tsv`. Nothing was run. CHECK is not a pass until read.

Result for the whole batch: none of the ten rows has an Owed bullet in its row (checked at line 13 and in the register join; the rows carry only a VERIFIED note). Each verdict is therefore "unjudged": there is no Owed text to compare the test body against. The plan test named for each row exists at devel head.

| Row | Plan test(s) (file present at devel) | Verdict | Reason |
|---|---|---|---|
| K054 | `tests/test_k37_segment_rebuild.py`, `tests/test_k54_member2_unmount.py`, `tests/test_k54_member_down_fence.py` | unjudged | No Owed bullet in the row. |
| K055 | `tests/test_b6_unavailable.py` | unjudged | No Owed bullet in the row. |
| K062 | `tests/test_client_metadata_authority.py` | unjudged | No Owed bullet in the row. |
| K063 | `tests/test_client_metadata_authority.py` | unjudged | No Owed bullet in the row. Same test as K062; the two rows cannot be told apart by the plan. |
| K064 | `tests/test_readdir_permission_authority.py` | unjudged | No Owed bullet in the row. |
| K066 | `tests/test_append_reservation_reply.py` | unjudged | No Owed bullet in the row. |
| K069 | `tests/test_attribute_authority_errno.py` | unjudged | No Owed bullet in the row. |
| K070 | `tests/test_create_credentials.py` | unjudged | No Owed bullet in the row. |
| K074 | `tests/test_ao_readdir_live.py`, `tests/test_dir_migrate_visibility.py`, `tests/test_meta_apply.c` | unjudged | No Owed bullet in the row. |
| K075 | `tests/test_ao_readdir_live.py`, `tests/test_dir_migrate_route.py`, `tests/test_forward_once.py` | unjudged | No Owed bullet in the row. |

## Notes for the tech lead

- All ten rows are VERIFIED with a Dec 11 note ("every plan check PASS on `2e855776f`"). They stay CHECK in plan-vs-blocks because the group has no Owed line to read against. Either write an Owed bullet for each row or move the rows out of the CHECK list.
- K062 and K063 share a plan test, and K074 and K075 share two. The plan cannot separate them.
- Not checked: the test bodies themselves, since no Owed text exists to match them to.
