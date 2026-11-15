#!/usr/bin/env python3
"""Restore the old foreign-parent read in the captured batch (own copy only).
Compile that product object into a copy of libefs.a and run the real metadata
unit. A compiler/linker error or hang is not a killed mutant. Keep all output.
Run on intel2 under the T3 host lock after fix build and before timing pairs.
"""
import os, shutil, subprocess
from pathlib import Path
home=Path.home();src=home/'efs-t3/final';dst=home/'efs-t3/mutant-oldread-r3';art=home/'efs-artifacts/t3-20261114'
assert Path('/tmp/efs-six-tasks-20261114-intel2.lock/owner').read_text().strip()=='T3 codex/t3-k136-site4-20261114 chat=01a1dd0d-5714-7fb3-9353-179e8685ffc8 owner=maik'
assert not dst.exists(), 'preserve prior mutant evidence: choose/review a new owned path'
dst.mkdir();text=(src/'src/meta/meta_apply/create.c').read_text()
assert text.count('if (capture) {')==1
(dst/'create.c').write_text(text.replace('if (capture) {','if (0 && capture) {',1))
shutil.copyfile(src/'libefs.a',dst/'libefs.a')
with (art/'mutant-real-unit.log').open('w') as log:
    commands=[['gcc','-O3','-g','-std=gnu11','-D_GNU_SOURCE','-Wall','-Wextra','-I'+str(src/'include'),'-I'+str(src/'src/meta/meta_apply'),'-c',str(dst/'create.c'),'-o',str(dst/'create.o')],
        ['ar','rcs',str(dst/'libefs.a'),str(dst/'create.o')],
        ['gcc','-O3','-g','-std=gnu11','-D_GNU_SOURCE','-I'+str(src/'include'),'-I'+str(src/'tests'),str(src/'tests/test_meta_apply.c'),str(dst/'libefs.a'),'-lpthread','-lm','-ldl','-libverbs','-o',str(dst/'test_meta_apply')]]
    for command in commands:
        log.write(repr(command)+'\n');log.flush()
        rc=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT).returncode
        if rc:
            (art/'mutant-real-unit.verdict').write_text(f'SETUP FAIL rc={rc}\n');raise SystemExit(2)
    rc=subprocess.run([str(dst/'test_meta_apply')],stdout=log,stderr=subprocess.STDOUT,env={**os.environ,'TMPDIR':str(home/'efs-t3/tmp')}).returncode
(art/'mutant-real-unit.rc').write_text(str(rc)+'\n')
text=(art/'mutant-real-unit.log').read_text()
assert rc==1 and 'captured lane generation' in text,text[-4000:]
(art/'mutant-real-unit.verdict').write_text('KILLED by real metadata unit captured lane generation assertions (not timeout/setup)\n')
