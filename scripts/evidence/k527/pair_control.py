# positive control: a background REPORT with chunk records of one file must be taken by EFS_FAULT_REPORT_DELAY
import os, subprocess, sys, time
exe, seed, mnt, log, delay = sys.argv[1:]
os.makedirs(mnt, exist_ok=True)
f = open(log, 'ab')
p = subprocess.Popen([exe, seed, mnt, '-f'], stdin=subprocess.DEVNULL, stdout=f, stderr=f,
                     env=dict(os.environ, EFS_FAULT_REPORT_DELAY=delay))
for _ in range(300):
    if os.path.ismount(mnt):
        break
    time.sleep(0.1)
try:
    fd = os.open(mnt + '/control-%d' % os.getpid(), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with open(delay, 'w') as d:
        d.write('%d 3000' % os.fstat(fd).st_ino)
    for i in range(1536):
        os.write(fd, bytes([i % 251]) * (1 << 20))
    time.sleep(8)
    t = open(log, 'rb').read()
    print('before close: delayed=%d done=%d report-landed=%d' % (t.count(b'fault-report-delay ino='),
          t.count(b'fault-report-delay-done'), t.count(b'report-landed:')))
    os.close(fd)
finally:
    subprocess.run(['fusermount3', '-u', mnt], timeout=600)
    print('client exit', p.wait(600))
    for line in open(log, 'rb').read().splitlines():
        if b'fault-report' in line or b'report-landed' in line:
            print(line.decode()[:160])
