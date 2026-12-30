"""D173: a private cluster of metadata-only members for the live cells d173_meta_*.py.

Ports 127.0.0.1:BASE..BASE+n-1. Every store lies under WORKDIR (under EFS_STORE_ROOT)."""
import pathlib
import signal
import socket
import subprocess
import time

TREE = pathlib.Path(__file__).resolve().parents[2]


class Cluster:
    def __init__(self, work, base, size=3):
        work.mkdir(parents=True)
        self.work, self.base, self.members = work, base, {}
        try:
            for i in range(1, size + 1):
                self.start(i)
                self.listening(i)
            self.wait("mkfs", lambda: self.mgmt("mkfs", self.ep(1))[0] == 0)
        except BaseException:
            for p in self.members.values():
                p.kill()
                p.wait()
            raise

    def ep(self, i):
        return f"127.0.0.1:{self.base + i - 1}"

    def start(self, i, seed=1):
        argv = [str(TREE / "efsd")]
        argv += [self.ep(i)] if i == 1 else ["--join", self.ep(seed), "--listen", self.ep(i)]
        store = self.work / f"n{i}"
        store.mkdir(exist_ok=True)
        argv += [str(store), "--metadata-only", "--discovery-port", "0"]
        if i == 1 and not (store / "mdraft" / "identity.bin").exists():
            # K498: the first member of a new cluster is founded once, then started without the option.
            subprocess.run([argv[0], "--init-cluster", *argv[1:]], check=True, timeout=60)
        with (self.work / f"n{i}.log").open("a") as log:
            self.members[i] = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT)

    def listening(self, i):
        def probe():
            try:
                socket.create_connection(("127.0.0.1", self.base + i - 1), timeout=1).close()
                return True
            except OSError:
                return False
        self.wait(f"member {i} listening", probe)

    def mgmt(self, *args, timeout=60):
        p = subprocess.run([str(TREE / "efs-mgmt"), *map(str, args)], capture_output=True, text=True,
                           timeout=timeout)
        return p.returncode, p.stdout + p.stderr

    def wait(self, what, probe, timeout=120):
        end = time.monotonic() + timeout
        while True:
            got = probe()
            if got:
                return got
            assert time.monotonic() < end, f"timeout: {what}"
            time.sleep(0.5)

    def stop(self):
        for p in self.members.values():
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
        return [p.wait(timeout=120) for p in self.members.values()]
