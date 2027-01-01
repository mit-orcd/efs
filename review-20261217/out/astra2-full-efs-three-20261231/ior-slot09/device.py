"""Sample the backing volume and only our own member, outside the I/O path."""
import csv
import os
from pathlib import Path
import threading
import time

FIELDS = ('reads writes merged sectors write_ms in_flight busy_ms time_in_queue_ms '
          'flushes flush_ms utime stime threads ticks_per_s read_sectors read_ms '
          'discards discard_sectors discard_ms temp_mC free_bytes process_read_bytes '
          'process_write_bytes process_cancelled_bytes').split()


def read_int(path, default=''):
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError, AttributeError):
        return default


def device_info(slot):
    dev = slot.stat().st_dev
    path = Path('/sys/dev/block/%d:%d' % (os.major(dev), os.minor(dev))).resolve(strict=True)
    disk = path.parent if (path / 'partition').is_file() else path
    controller = (disk / 'device').resolve()
    temp = next((p for pattern in ('hwmon*/temp1_input','hwmon/hwmon*/temp1_input')
                 for p in controller.glob(pattern) if p.is_file()), None)
    return path, temp


def sample(path, temp, proc, slot):
    stamp = time.monotonic_ns()
    now = time.time_ns()
    counters = list(map(int, (path/'stat').read_text().split()))
    fields = (proc/'stat').read_text().rsplit(')', 1)[1].split()
    try:
        io = {k: int(v) for k, v in (l.split(':') for l in (proc/'io').read_text().splitlines())}
    except OSError:
        io = {}
    fs = os.statvfs(slot)
    data = [counters[idx] if idx < len(counters) else '' for idx in (0,4,5,6,7,8,9,10,15,16)]
    data += [int(fields[11]), int(fields[12]), int(fields[17]), os.sysconf('SC_CLK_TCK')]
    data += [counters[idx] if idx < len(counters) else '' for idx in (2,3,11,13,14)]
    data += [read_int(temp), fs.f_bavail * fs.f_frsize]
    data += [io.get(k, '') for k in ('read_bytes','write_bytes','cancelled_write_bytes')]
    assert len(data) == len(FIELDS)
    return [stamp, now, slot, path.name, *data]


class Device:
    def __init__(self, slot, member, folder):
        self.path, self.temp = device_info(slot)
        self.proc = Path('/proc/%d' % member.pid)
        self.slot = slot
        self.out = folder/'store-device.tsv'
        self.stop = threading.Event()
        self.error = None
        self.rows = []
        self.thread = threading.Thread(target=self.collect, daemon=True)
        self.thread.start()

    def collect(self):
        try:
            while not self.stop.is_set():
                r = sample(self.path, self.temp, self.proc, self.slot)
                self.rows.append(r)
                self.stop.wait(max(.01, .1-(time.monotonic_ns()-r[0])/1e9))
        except Exception as e:
            self.error = repr(e)

    def finish(self):
        self.stop.set()
        self.thread.join(4)
        if self.error:
            print('device sample failed:', self.error, flush=True)
        with self.out.open('x') as f:
            w = csv.writer(f, delimiter='\t', lineterminator='\n')
            w.writerow(['ns','epoch_ns','slot','device',*FIELDS])
            w.writerows(self.rows)
