# When can we stop a new three-member cluster?

Design before code • astra/meta-102 • 6adc146a2dda

**Wait for two stored records on each member.** In `src/server/raft_host.c`, `host_form` proposes MKFS to group 0. Each voter’s `apply_mkfs_cmd` writes the root, salt and first membership at the root anchor. `host_mkfs_committed` reads back the chosen values. `host_formation_notify` and `host_learn_membership` let each member save its identity and membership through `member_store_learn` in `src/server/member_store.c` and attach group 2. This separate file cannot prove either database key is present.

Group 2 elects a leader. Its SALT proposal can now commit. Each voter’s `apply_salt_cmd` stores the chosen salt and membership on the second anchor. In each group `host_apply` writes the record and cursor together. The key can be readable before the local log sync finishes. `host_publish_cursor` publishes the cursor only after a successful sync. Members can finish in different orders. Quorum commit alone does not cover all three.

**Why the counts differ.** At first agreed leaders, group 2 was absent in 5/20 ordinary release starts, 4/20 reduced starts before the retry and 10/20 reduced starts after it. In release trial 3 no SALT reached the log. In retry trial 1 the call still returned NOT_PRIMARY during shutdown. The old loop quit on a transient error. Retrying up to 200 times with 50 ms pauses can keep the membership thread in `host_auto_form`, delaying its next `host_notice_pump`. Neither orders shutdown after SALT. These small unpaired samples explain how the race survives, not a measured cause of the increase.

After stopping between commit and apply, `stopped_anchors` in `src/server/member_store.c` refused all three starts.

```
member store refused: member 1: missing membership anchor in group 2
member store refused: member 2: missing membership anchor in group 2
member store refused: member 3: missing membership anchor in group 2
```

A member could in principle replay a locally provable committed entry after checking its history, identity and cursor. If SALT never committed, only the group can finish. Copying the first anchor would invent agreement. Leave restart unchanged.

**Signal.** In `server_raft_host_status`, use one spare word for `formation_complete`. Under the apply lock require two hosted groups, both records decoded and equal to the local membership and both current KV cursors covered by successful local syncs. Return zero if evidence is missing or behind. Print the field in `efs-mgmt raft-status` and log the first positive observation once per process. Wait for all three distinct voters, then stop normally, read all six keys independently and restart the same stores. No extra write, no additional sync and no fixed waiting time.
