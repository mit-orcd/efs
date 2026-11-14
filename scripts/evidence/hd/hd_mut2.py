#!/usr/bin/env python3
"""Review-round mutants for Task HD: python3 hd_mut2.py TREE (a built tree: libefs.a, tests/test_meta_apply).
Each mutant edits one place, runs the named test, expects rc != 0, restores the file. Prints one line per mutant."""
import subprocess, sys
from pathlib import Path
root = Path(sys.argv[1])
H, M, N, A = 'src/server/raft_host.c', 'include/efs/meta_cmd.h', 'src/meta/meta_apply/namespace.c', 'src/meta/meta_apply/attr.c'
PY = lambda t: ['python3', 'tests/' + t]
META = ['sh', '-c', 'make tests/test_meta_apply >/dev/null 2>&1 && ./tests/test_meta_apply']
MUTANTS = [
    ('leader-fill-dropped', H, '        cmd = cp;\n    }\n    rc = host_propose_impl', '    }\n    rc = host_propose_impl', PY('test_k136_stage_hint_fill.py')),
    ('fill-first-item-only', H, 'host_stage_hint_one(h, cp + at, len);', 'if (i == 0) host_stage_hint_one(h, cp + at, len);', PY('test_k136_stage_hint_fill.py')),
    ('hinted-no-role-check', H, '        if (!leader)\n            return host_propose_impl', '        if (leader < 0)\n            return host_propose_impl', PY('test_k136_stage_hint_fill.py')),
    ('hinted-no-tag-gate', H, 'if (host_tag_bad(group, cmd, clen) || host_group_incompatible(h, group))', 'if (host_group_incompatible(h, group))', PY('test_k136_stage_hint_fill.py')),
    ('hinted-counts-twice', H, 'if (host_tag_bad(group, cmd, clen) || host_group_incompatible(h, group))', 'if (host_tag_refused(group, cmd, clen) || host_group_incompatible(h, group))', PY('test_submit_unknown_tag.py')),
    ('tag16-admitted', M, 'static inline int efs_md_cmd_applicable(uint8_t tag)\n{\n    switch (tag) {', 'static inline int efs_md_cmd_applicable(uint8_t tag)\n{\n    switch (tag) {\n    case 16:', PY('test_submit_unknown_tag.py')),
    ('tag16-not-retired', M, '((c) == 16 || (c) == 17', '((c) == 17', PY('test_meta_cmd_namespace.py')),
    ('unlink-probes-foreign', N, 'if (rc == EFS_OK && efs_raft_shard_group(hsh) == efs_raft_shard_group(psh) &&', 'if (rc == EFS_OK &&', META),
    ('name-always-in-group', N, '    return efs_raft_shard_group(efs_kv_dentry_shard(parent, name, prow.layout)) == group;', '    return 1;', META),
    ('unlink-apply-no-name-check', H, 'rc = !efs_meta_apply_name_in_group(h->kv, parent, name, group) ? EFS_ERR_BUSY :\n         efs_meta_apply_unlink_op', 'rc = efs_meta_apply_unlink_op', PY('test_apply_unsupported.py')),
    ('rmdir-apply-no-name-check', H, 'rc = !efs_meta_apply_name_in_group(h->kv, parent, name, group) ? EFS_ERR_BUSY :\n         efs_meta_apply_rmdir_op', 'rc = efs_meta_apply_rmdir_op', PY('test_apply_unsupported.py')),
    ('unlink-name-check-dead', H, 'rc = !efs_meta_apply_name_in_group(h->kv, parent, name, group) ? EFS_ERR_BUSY :\n         efs_meta_apply_unlink_op', 'rc = 0 && !efs_meta_apply_name_in_group(h->kv, parent, name, group) ? EFS_ERR_BUSY :\n         efs_meta_apply_unlink_op', PY('test_apply_unsupported.py')),
    ('rmdir-name-check-dead', H, 'rc = !efs_meta_apply_name_in_group(h->kv, parent, name, group) ? EFS_ERR_BUSY :\n         efs_meta_apply_rmdir_op', 'rc = 0 && !efs_meta_apply_name_in_group(h->kv, parent, name, group) ? EFS_ERR_BUSY :\n         efs_meta_apply_rmdir_op', PY('test_apply_unsupported.py')),
    ('utimens-home-group-unchecked', H, 'if (!u.lane_bits && efs_raft_shard_group(efs_kv_inode_shard(ino)) != group)', 'if (0)', PY('test_apply_unsupported.py')),
    ('append-rsv-dispatch-restored', H, '    if (cmd[0] == EFS_MD_CMD_DIR)\n        return apply_dir_cmd', '    if (cmd[0] == 16)\n        return EFS_ERR_UNSUPPORTED; /* APPEND_RSV */\n    if (cmd[0] == EFS_MD_CMD_DIR)\n        return apply_dir_cmd', PY('test_apply_unsupported.py')),
]
bad = 0
for name, f, old, new, cmd in MUTANTS:
    p = root / f
    src = p.read_text()
    assert src.count(old) == 1, (name, src.count(old))
    p.write_text(src.replace(old, new))
    try:
        r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=900)
    finally:
        p.write_text(src)
    killed = r.returncode != 0
    bad += not killed
    why = (r.stderr.strip().splitlines() or r.stdout.strip().splitlines() or [''])[-1][:110]
    print(f'{"KILLED  " if killed else "SURVIVED"} {name}: rc={r.returncode} {why}', flush=True)
subprocess.run(['make', 'tests/test_meta_apply'], cwd=root, capture_output=True)
print('survivors:', bad)
sys.exit(1 if bad else 0)
