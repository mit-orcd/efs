#!/usr/bin/env python3
"""link_trace.py [--cells SETUP:CALL,...] [--lines FILE:LINE,...]

Which line replaces the mount's row for `f` during link()/rename()? gdb (attached to mount a's efs-fuse, no change to the
binary) breaks on efs_export_upsert_inode for f's inode around the write and the one call and prints the size put into
the row and the callers, and on the local mirror calls (efs_export_link, _rename_at, _rename) with their return values.
Setup as in link_size.py, one round, 128 KiB synced base and 4 KiB unflushed: SETUP = dirty (g does not exist) |
stale-dirty (a created g, b unlinked it) | stale-dir (a made directory g, b removed it); CALL = link | rename.
--lines: also print `line FILE:LINE` when execution reaches it (to name the branch that returned).
Needs gdb, symbols in efs-fuse and permission to attach (kernel.yama.ptrace_scope=0).
Prints `FACTS trace {json}` per cell, followed by gdb's output.
"""
import argparse, json, os, signal, subprocess, time

import lib

ap = argparse.ArgumentParser()
ap.add_argument('--cells', default='dirty:link,stale-dirty:link,dirty:rename,stale-dirty:rename,stale-dir:rename')
ap.add_argument('--lines', default='')
a = ap.parse_args()
BASE, LEN = lib.CHUNK, 4096
# gdb's Python: breakpoints that print and resume by themselves (a `finish` in a command list would end the session)
BREAKS = '''
class Ret(gdb.FinishBreakpoint):
    def __init__(self, name):
        super().__init__(internal=True)
        self.name = name
    def stop(self):
        print('ret %s %s' % (self.name, self.return_value))
        return False
class Fn(gdb.Breakpoint):
    def stop(self):
        Ret(self.location)
        return False
class Upsert(gdb.Breakpoint):
    def stop(self):
        rec = gdb.selected_frame().read_var('rec')
        if int(rec['ino']) == INO:
            print('upsert size=%d' % int(rec['size']))
            gdb.execute('bt 3')
        return False
for name in ('efs_export_link', 'efs_export_rename_at', 'efs_export_rename'):
    Fn(name)
Upsert('efs_export_upsert_inode')
class Line(gdb.Breakpoint):
    def stop(self):
        print('line ' + self.location)
        return False
for where in LINES:
    Line(where)
'''

with lib.cluster('trace') as (work, c, m):
    A, B = m['a'].path, m['b'].path
    for n, spec in enumerate(a.cells.split(',')):
        setup, call = spec.split(':')
        f, g = A / ('t%d.f' % n), A / ('t%d.g' % n)
        fd = os.open(f, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        os.pwrite(fd, b'b' * BASE, 0)
        os.fsync(fd)
        if setup.startswith('stale'):
            if setup == 'stale-dir':
                os.mkdir(g)
                os.rmdir(B / g.name)
            else:
                os.close(os.open(g, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
                os.unlink(B / g.name)
            end = time.monotonic() + 20
            while os.path.lexists(g):
                assert time.monotonic() < end, 'a still sees the removed name'
                time.sleep(0.05)
        ino = os.fstat(fd).st_ino
        cmds, out = work / ('gdb%d.cmds' % n), work / ('gdb%d.log' % n)
        cmds.write_text('set pagination off\nset print thread-events off\npython\nINO = %d\nLINES = %r\n%send\n'
                        'echo armed\\n\ncontinue\ndetach\n' % (os.fstat(fd).st_ino, [x for x in a.lines.split(',') if x], BREAKS))
        with open(out, 'w') as log:
            gdb = subprocess.Popen(['gdb', '-q', '-batch', '-p', str(m['a'].p.pid), '-x', str(cmds)], stdout=log,
                                   stderr=subprocess.STDOUT)
            end = time.monotonic() + 60
            while 'armed' not in out.read_text(errors='replace'):
                assert time.monotonic() < end and gdb.poll() is None, out.read_text(errors='replace')[-2000:]
                time.sleep(0.1)
            # the write comes after gdb has attached, so that nothing has published it when the call is made
            os.pwrite(fd, b't' * LEN, BASE)
            _, rc, _ = lib.call(os.link if call == 'link' else os.rename, f, g)
            size = lib.call(lambda: os.stat(g if call == 'rename' else f).st_size)[0]
            gdb.send_signal(signal.SIGINT)
            gdb.wait(60)
        os.fsync(fd)
        os.close(fd)
        final = os.stat(B / (g.name if call == 'rename' else f.name)).st_size
        text = out.read_text(errors='replace')
        print('FACTS trace ' + json.dumps(dict(ino=ino, parent=os.stat(A).st_ino, cell=spec, call=rc, written=BASE + LEN, stat_after_call=size,
                                              other_mount_after_close=final, upserts=text.count('upsert size='))),
              flush=True)
        print(''.join(line + '\n' for line in text.splitlines() if line.startswith(('upsert', 'ret ', 'line ', '#'))), flush=True)
