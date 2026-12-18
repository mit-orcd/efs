# CHECK rows, batch 2 of 5 (redo): plan test bodies against the row's Invariant, Reproducer or Owed line

Source only. Read at devel `8d54b39d2`. Plan group G (tcp, `make test-all`). Nothing was run.

Rule applied (tech lead, correction 1): judge the plan test against the row's Invariant line and Reproducer, and its Owed line. Use matches / narrower / does not match. "Unjudged" only if the row has none of the three.

Result: none of the ten rows has an Invariant, Reproducer or Owed bullet. Checked by grep in each row file (`^- Invariant`, `^- Reproducer`, `^- Owed`, and the word "invariant", "reproducer", "owed" anywhere: zero bullets). K045, K046, K047 and K054 use the word "Owed" in running text only. So all ten are **unjudged**, as the rule allows, and each row's claim is quoted from its `## Item` section below so the tech lead can write the missing bullet.

| Row | Claim (`## Item`, quoted in part) | Plan test(s) | Verdict |
|---|---|---|---|
| K054 | "Member-down clean unmount: a clean client stop fails at the session revoke (`revoke rc=-13 phase=storage-fence`) while any member is down, because the storage fence must reach every configured member" | `test_k37_segment_rebuild`, `test_k54_member2_unmount`, `test_k54_member_down_fence` | unjudged: no Invariant/Reproducer/Owed bullet |
| K055 | "Task AI real-RDMA full gate on fcstor015" | `test_b6_unavailable` | unjudged: no bullet. The item names an RDMA gate on one host; the plan test is TCP (G). Noted, not a verdict. |
| K062 | "Task BB: dirty inode overlays replaced fresh RPC metadata wholesale ... stale mapping freshness could still expose discarded bytes after shrink/regrow" | `test_client_metadata_authority` | unjudged: no bullet |
| K063 | "Task BB" (same group as K062) | `test_client_metadata_authority` | unjudged: no bullet. Its item text is only "Task BB"; the plan test is identical to K062's. |
| K064 | "Task BB" | `test_readdir_permission_authority` | unjudged: no bullet |
| K066 | "Task EIO" | `test_append_reservation_reply` | unjudged: no bullet. The item text is only "Task EIO". |
| K069 | "Task EIO" | `test_attribute_authority_errno` | unjudged: no bullet. The item text is only "Task EIO". |
| K070 | "Task EIO" | `test_create_credentials` | unjudged: no bullet. The item text is only "Task EIO". |
| K074 | "Task AO: a COMMITted cross-group directory migration whose destination participant is unresolved ... was invisible to materialized-only READDIR" | `test_ao_readdir_live`, `test_dir_migrate_visibility`, `test_meta_apply.c` | unjudged: no bullet |
| K075 | "Task AO" | `test_ao_readdir_live`, `test_dir_migrate_route`, `test_forward_once` | unjudged: no bullet. The item text is only "Task AO". |

## Notes for the tech lead

- Six rows (K063, K064, K066, K069, K070, K075) have an Item that is only a task label ("Task BB", "Task EIO", "Task AO"). They cannot be judged against any claim until the row says what must hold.
- K062/K063 and K074/K075 share plan tests. The plan cannot separate them.
- Not checked: the test bodies themselves, since there is no claim to match them against.
