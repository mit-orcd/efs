#!/usr/bin/env python3
"""K177: `client.sh stop` while the client is between closing /dev/fuse and
removing its control socket.

The real client.sh and client_processes.py run against a stand-in daemon (name
efs-fuse, /dev/fuse, a control socket, a stop record) that stops in that window
until the test lets it go. efs-fuse --stop, mountpoint and fusermount3 are
mocks. No step is timed: the daemon moves on a FIFO cue, and its exit is awaited
on a pidfd.
"""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
if not sys.platform.startswith('linux') or not os.path.exists('/dev/fuse'):
    print('NOTRUN: K177 stop window needs Linux and /dev/fuse')
    raise SystemExit(0)
spec = importlib.util.spec_from_file_location('clients', root/'scripts/client_processes.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

DAEMON = '''
import ctypes, os, socket, sys
endpoint, record, cue, ack = sys.argv[2:6]
ctypes.CDLL(None).prctl(15, b"efs-fuse", 0, 0, 0)
def publish(phase):
    with open(record + ".tmp", "w") as f:
        f.write(f"pid={os.getpid()} phase={phase} step=0 total=0 rc=0 reason=-\\n")
    os.rename(record + ".tmp", record)
def wait_for(word):
    with open(cue) as f:
        got = f.read().strip()
    assert got == word, got
fuse = os.open("/dev/fuse", os.O_RDWR)
control = socket.socket(socket.AF_UNIX)
control.bind(endpoint)
control.listen(4)
publish("serving")
print("READY", flush=True)
wait_for("unmount")
publish("detached")          # efs_stop_detach(), before fuse_session_unmount()
os.close(fuse)
with open(ack, "w") as f:
    f.write("closed\\n")
wait_for("release")          # held: /dev/fuse closed, endpoint still held
control.close()              # efs_stop_finish()
os.unlink(endpoint)
publish("done")              # efs_stop_exit() for the tool that asked
'''

# Runs in place of scripts/client_processes.py: the real tool, plus the point at
# which it lets the daemon go.
SHIM = '''
import importlib.util, os, select, sys
spec = importlib.util.spec_from_file_location("real", os.environ["REAL_TOOL"])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
held, release_at = int(os.environ["HELD_PID"]), os.environ["RELEASE_AT"]
def release():
    gone = os.pidfd_open(held)
    with open(os.environ["CUE"], "w") as f:
        f.write("release")
    assert select.select([gone], [], [], 30)[0], "held client did not exit"
    os.close(gone)
    open(os.environ["RELEASED"], "w").close()
def due(point):
    return release_at == point and not os.path.exists(os.environ["RELEASED"])
real_descriptors, real_await, real_record = m.descriptors, m.await_exit, m.stop_record
def descriptors(proc, pid):
    links = real_descriptors(proc, pid)
    # The client finishes right after the tool has listed its descriptors.
    if pid == held and "/dev/fuse" not in links and due("judged"):
        release()
    return links
def await_exit(*args, **kwargs):
    def stop_record(*a, **kw):
        # The client finishes once the tool is waiting for it.
        if due("waiting"):
            release()
        return real_record(*a, **kw)
    m.stop_record = stop_record
    return real_await(*args, **kwargs)
m.descriptors, m.await_exit = descriptors, await_exit
try:
    sys.exit(m.main())
except (RuntimeError, OSError) as exc:
    print(f"ERROR: {exc}", file=sys.stderr)
    sys.exit(2)
'''

MOCKS = {
    'efs-fuse': '#!/bin/bash\n[ "$1" = --resume ] && exit 0\nexit "$CONTROL_RC"\n',
    # As the kernel unmount does to the client: its loop ends, it closes /dev/fuse.
    'bin/fusermount3': '#!/bin/bash\necho -n unmount > "$CUE"\nread -r line < "$ACK"\n: > "$STOP_MOUNTS"\n',
}


def case(release_at, detached=False):
    with tempfile.TemporaryDirectory(prefix='efs-k177-window-') as directory:
        task = Path(directory)
        (task/'scripts').mkdir()
        (task/'bin').mkdir()
        # K452: the script reads the mount table only, so the mock is the table (fusermount3 empties it).
        sh = (root/'scripts/client.sh').read_text()
        assert ' /proc/mounts' in sh
        (task/'scripts/client.sh').write_text(sh.replace(' /proc/mounts', ' "$STOP_MOUNTS"'))
        (task/'scripts/client_processes.py').write_text(SHIM)
        for name, text in MOCKS.items():
            (task/name).write_text(text)
            (task/name).chmod(0o755)
        mount = str(task/'mnt')
        cue, ack = str(task/'cue'), str(task/'ack')
        os.mkfifo(cue)
        os.mkfifo(ack)
        (task/'mounts').write_text(f'efs {mount} fuse.efs rw 0 0\n')
        endpoint, record = m.endpoint(mount), m.stop_record_path(mount)
        env = dict(os.environ, PATH=str(task/'bin') + ':' + os.environ['PATH'],
                   REAL_TOOL=str(root/'scripts/client_processes.py'), CUE=cue, ACK=ack,
                   STOP_MOUNTS=str(task/'mounts'), RELEASED=str(task/'released'),
                   RELEASE_AT=release_at, CONTROL_RC='1' if detached else '0')
        daemon = subprocess.Popen([sys.executable, '-c', DAEMON, mount, endpoint, record, cue, ack],
                                  stdout=subprocess.PIPE, text=True)
        try:
            assert daemon.stdout.readline().strip() == 'READY'
            env['HELD_PID'] = str(daemon.pid)
            if detached:  # lazy unmount before any stop: the same window, and it stays
                subprocess.run(['bash', str(task/'bin/fusermount3')], env=env, check=True, timeout=30)
            results = []
            for flags in ([], ['--force-discard']) if detached else ([],):
                results.append(subprocess.run(
                    ['bash', str(task/'scripts/client.sh'), 'stop', *flags, mount],
                    env=env, capture_output=True, text=True, timeout=60))
            return mount, daemon.pid, results, daemon.poll(), (task/'released').exists()
        finally:
            if daemon.poll() is None:
                daemon.kill()
            daemon.wait()
            for path in (endpoint, record, record + '.tmp'):
                Path(path).unlink(missing_ok=True)


# An ordinary stop succeeds wherever in the window the client moves on.
for point in ('waiting', 'judged'):
    mount, pid, (stop,), exit_code, released = case(point)
    assert released, (point, stop.stdout, stop.stderr)
    assert stop.returncode == 0 and f'Unmounted {mount}' in stop.stdout, (point, stop.stdout, stop.stderr)
    assert 'refusing' not in stop.stderr and exit_code == 0, (point, stop.stderr, exit_code)
    print(f'K177 stop window: client finishes while the tool is {point}: exit 0, Unmounted PASS')

# The mirror: the same window, but the client was detached and does not leave.
mount, pid, (stop, force), exit_code, released = case('never', detached=True)
assert exit_code is None and not released
for result in (stop, force):
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert f'efs-fuse PID {pid} remains alive (detached): phase detached' in result.stderr, result.stderr
    assert 'Unmounted' not in result.stdout and 'Not mounted' not in result.stdout, result.stdout
assert 'force cannot discard' in force.stderr and 'SIGTERM' in force.stderr, force.stderr
print('K177 stop window: detached client held in the window: stop and force exit 1 with PID and state PASS')
