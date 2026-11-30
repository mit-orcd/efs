"""Owned FIFO used by the K171 raw-reserve delivery barrier."""
import os
from pathlib import Path


class AppendReservePause:
    def __init__(self, path):
        self.path = Path(path)
        self.selector = Path(str(path) + '.select')
        self.fd = None

    def arm(self, ino, length, uuid, epoch):
        assert self.fd is None
        os.mkfifo(self.path, 0o600)
        try:
            # An owned reader/writer prevents open/read races and EPIPE if the
            # hook has marked ready but has not opened its read descriptor yet.
            self.fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)
            self.selector.write_text(f'{ino} {length} {uuid} {epoch}\n')
        except BaseException:
            self.release()
            raise

    def release(self):
        # Remove admission first: a retry must never open a second held FIFO.
        self.selector.unlink(missing_ok=True)
        self.path.unlink(missing_ok=True)
        if self.fd is not None:
            try:
                os.write(self.fd, b'R')
            finally:
                os.close(self.fd)
                self.fd = None


class AppendWriter:
    """One write measured from thread entry, including the delivery handshake."""
    def __init__(self, write, clock):
        import threading
        self.clock = clock
        self.started = threading.Event()
        self.began = None
        self.finished = None
        self.result = None
        self.error = None

        def run():
            self.began = clock()
            self.started.set()
            try:
                self.result = write()
            except BaseException as error:
                self.error = error
            finally:
                self.finished = clock()

        self.thread = threading.Thread(target=run, daemon=True)

    def start(self):
        self.thread.start()
        assert self.started.wait(5), 'SETUP: append writer never entered'

    def join_before(self, end):
        self.thread.join(max(0.0, end - self.clock()))
        return not self.thread.is_alive()

    def cleanup(self, pause, resume, abort, bound):
        """Return True only for ordinary completion; cancellation is always FAIL."""
        pause.release()
        resume()
        if not self.thread.is_alive():
            return True
        if self.join_before(self.began + bound):
            return True
        # Caller irrevocably records FAIL and aborts only its exact owned client.
        abort(self.clock() - self.began)
        self.thread.join(5)
        assert not self.thread.is_alive(), 'FAIL: append writer survived owned-client abort; retain ownership'
        return False


def stop_members(procs, ids, end, clock, sleep, waitpid=os.waitpid):
    """A sent SIGSTOP is not the fault boundary; observe both owned children."""
    import signal
    pending = {}
    for i in ids:
        proc = procs[i]
        assert proc.poll() is None, f'SETUP: member {i} exited before stop'
        proc.send_signal(signal.SIGSTOP)
        pending[proc.pid] = (i, proc)
    while pending:
        assert clock() < end, 'SETUP: members did not acknowledge SIGSTOP within write bound'
        for pid, (i, proc) in list(pending.items()):
            try:
                got, status = waitpid(pid, os.WUNTRACED | os.WNOHANG)
            except ChildProcessError as error:
                raise AssertionError(f'SETUP: member {i} lost child ownership before stop') from error
            if got == 0:
                continue
            assert got == pid, f'SETUP: stop notification belongs to another child ({got}, expected {pid})'
            if os.WIFEXITED(status) or os.WIFSIGNALED(status):
                # Popen must retain the reaped exit status for ordinary cleanup.
                proc.returncode = os.waitstatus_to_exitcode(status)
                raise AssertionError(f'SETUP: member {i} exited before stopped notification ({proc.returncode})')
            assert os.WIFSTOPPED(status) and os.WSTOPSIG(status) == signal.SIGSTOP, \
                f'SETUP: member {i} did not report SIGSTOP'
            del pending[pid]
        if pending:
            sleep(0.001)
