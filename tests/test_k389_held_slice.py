#!/usr/bin/env python3
"""K389 host-path slice: the held branch of host_propose_impl (src/server/raft_host.c, lines between `#if EFS_FAULTS` and
`if (rc == EFS_OK && term)` inside the leader branch) runs verbatim against the real raft code in libefs.a.

A replica that takes the hold is retired in the unlock window (the stub host_fault_hold_file). The slice must return
NOT_PRIMARY, lift the cap on the replica it took the hold on (so a fresh append commits after re-activation), and not
submit. Stubs are checked against their definitions in raft_host.c. Needs libefs.a (make all); raft.c is compiled into
the harness with EFS_FAULTS, the way the fault daemon links it.
Usage: python3 tests/test_k389_held_slice.py [--mutant lift]   (lift: the retired branch's cap lift is removed; must FAIL)
Exit 0 pass, 1 fail, 2 setup (no libefs.a, or the source text moved)."""
import os, re, subprocess, sys, tempfile
from pathlib import Path
from sanitize_env import libefs  # K416: the libefs.a this harness links
from sanitize_env import cflags  # a sanitized libefs.a needs the flags here too

ROOT = Path(__file__).resolve().parents[1]
SRC = (ROOT / 'src/server/raft_host.c').read_text()
MAIN_C = ROOT / 'tests/k389_held_slice_main.c'
# (signature text in raft_host.c, the stub in the harness must contain it)
STUBS = ['static struct efs_raft *group_raft(struct efs_raft_host *h, uint8_t group)',
         'static int host_group_retired(struct efs_raft_host *h, uint8_t group)',
         'static int host_giveup_held(const uint8_t *cmd, uint32_t clen)',
         'static void host_fault_hold_file(const char *env)']
LIFT = '                    efs_raft_fault_ceiling(r, 0);\n'


def slice_text(lines):
    """The verbatim held branch: from the `#if EFS_FAULTS` before `uint64_t held_ix` through the `#endif` before the
    `if (rc == EFS_OK && term)` that follows it."""
    start = next(i for i, l in enumerate(lines) if l.strip() == 'uint64_t held_ix = 0, held_term = 0;')
    assert lines[start - 1].strip() == '#if EFS_FAULTS', 'slice start moved: %r' % lines[start - 1]
    end = next(i for i in range(start, len(lines)) if lines[i].strip() == 'if (rc == EFS_OK && term)')
    assert lines[end - 1].strip() == '#endif', 'slice end moved: %r' % lines[end - 1]
    return lines[start - 1:end]


def main(argv):
    mutant = argv[argv.index('--mutant') + 1] if '--mutant' in argv else None
    if mutant not in (None, 'lift'):
        print('usage: --mutant lift'); return 2
    lib = Path(libefs())
    if not lib.exists():
        print('K389 held slice: SETUP: libefs.a missing; run make all'); return 2
    stubs_src = MAIN_C.read_text()
    for sig in STUBS:
        if sig not in SRC:
            print('K389 held slice: SETUP: stub signature not in raft_host.c: ' + sig); return 2
        if sig not in stubs_src:
            print('K389 held slice: SETUP: harness stub differs from raft_host.c: ' + sig); return 2
    body = slice_text(SRC.splitlines(keepends=True))
    text = ''.join(body)
    if text.count('efs_raft_fault_ceiling(r, 0);') != 1 or LIFT not in text:
        print('K389 held slice: SETUP: the retired branch lift line moved; update LIFT'); return 2
    if mutant == 'lift':
        text = text.replace(LIFT, '')
    harness = MAIN_C.read_text().replace('    /*@SLICE@*/\n', text, 1)
    with tempfile.TemporaryDirectory(prefix='efs-k389slice-') as d:
        src = Path(d) / 'slice_main.c'
        src.write_text(harness)
        exe = Path(d) / 'slice'
        extra = os.environ.get('K389_SLICE_CFLAGS', '').split()   # e.g. -fsanitize=thread for a TSan libefs.a
        cc = ['cc', *cflags(), '-std=gnu11', '-Wall', '-Wextra', '-D_GNU_SOURCE', '-DEFS_FAULTS=1', '-I', str(ROOT / 'include'),
              '-I', str(ROOT / 'tests'), '-I', str(ROOT / 'src/common'), str(src),
              str(ROOT / 'src/raft/raft.c'), str(lib),  # the fault symbols: raft.c with the gate, ahead of the archive's
              '-pthread', '-lm', '-ldl', '-libverbs', '-o', str(exe)] + extra
        b = subprocess.run(cc, capture_output=True, text=True)
        if b.returncode:
            print('K389 held slice: SETUP: build failed\n' + b.stderr[-2000:]); return 2
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=600)
        out = (r.stdout + r.stderr).strip()
        print(out[-2000:])
        if r.returncode == 0:
            print('K389 held slice: PASS' + (' (mutant lift: NOT caught)' if mutant else ''))
            return 1 if mutant else 0
        print('K389 held slice: FAIL' + (' (mutant lift: caught)' if mutant else ''))
        return 0 if mutant else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
