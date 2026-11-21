#!/usr/bin/env python3
"""Run the X3 retry-window unit test against the refused earlier fix 1b24979d3.

Run in a disposable `git archive` of 1b24979d3, with this branch's tests/test_namespace_session.c
passed as argv[1]. The earlier fix has no efs_meta_apply_rmdir_group_admitted and no remove_probe, so
the test's calls are mapped to its efs_meta_apply_rmdir_admitted and the probe-only assertion is
dropped; everything else is the same text. Build tests/test_namespace_session and run it: the retry
must fail (not found, or the re-created name removed).
"""
from pathlib import Path
import re, sys
src = Path(sys.argv[1]).read_text()
a = src.index('static void split_retry_windows(void)')
a = src.rindex('/* K138 (review of Nov 15)', 0, a)
fn = src[a:src.index('\nint main(void)', a)]
fn = fn.replace('efs_meta_apply_rmdir_group_admitted(kv,1,name,2,&q,group,adm)', 'efs_meta_apply_rmdir_admitted(kv,1,name,2,&q,adm)')
fn = re.sub(r'  struct efs_opid_reply reply;\n  assert\(efs_meta_apply_remove_probe.*\n', '', fn)
p = Path('tests/test_namespace_session.c')
t = p.read_text()
t = t.replace('\nint main(void){', '\n' + fn + '\nint main(void){split_retry_windows();', 1)
p.write_text(t)
print('K138 old fix: retry-window test added to 1b24979d3')
