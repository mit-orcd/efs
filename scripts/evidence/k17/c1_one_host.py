#!/usr/bin/env python3
"""H-g (K17, 0a/D27, W125 closure C1): packed files modified under load by two clients of one cluster, one host.

Host-free port of scripts/evidence/orcd-mini/orcd_mini_c1.sh. 3 members, two mounts A (node 1) and B (node 2):
  A  scripts/evidence/w125/w125_concurrent.py ROOT SECONDS --writers 4 --readers 4 --deleters 2 --modifiers 4
  B  the same with --remote --readers 4 --deleters 2 --deleted-out FILE, started --b-delay s after A, for
     SECONDS - b-delay (it discovers A's published files by listing)
  a compaction loop `efs-mgmt pack-compact ADDR 64` every 60 s while A runs (as the original).
When both end: cross-check (every file A lost must be one B deleted; no deleted file reappears), then the mounts
stop. Pass (K17 criterion of Nov 27, coordinator): both workers exit 0 with `errors=0 mismatch=0 verified_bad=0`, a
clean cross-check, and every refused publication converged: no `publish-stalled`, `flush-meta`, `report-stuck`,
`report-no-progress`, `report-loop`, `report-sync-fail` or `report-slot-timeout` in any mount or member log, read after the
unmounts. A `pub-stale` refusal is the
member's designed STALE answer, which the client replays; its count per member and `why` is a figure with no limit.
Known gap: nothing ties one refusal to the final result of its publication (the server line has no publication id, and
the client writes no line for success after STALE).
B's final verification (since Nov 27) starts only after A's process has exited (every file closed; close is where efs
publishes): a read of it matching no version is `verified_bad`, and is read once more to say whether it stayed.
Mismatches B's running readers saw earlier, and which settled, are counted and printed as transient. --no-reread keeps
single-read verification; the writer hand-off is enforced in both modes. Both modes save every mismatching read (out/mismatch-a, -b)
and A's modification windows (out/a.stopped: name, version, operation, ok, start, end). Every file with a saved read is
read again from a fresh mount on member 3 after both clients ended (out/settled/NAME, or NAME.gone / NAME.error).
Proves: the C1 workload and its convergence checks on the candidate, TCP or RDMA, on one host (the original
two hosts were the two clients' machines, not a property of the check).
Does not prove: cross-host timing between the clients. The original run was 3600 s (70 min with setup); the
acceptance run uses --seconds 3600.
Quota per member (--quota, default 6G), a fixture figure from the workload, from the unthrottled first 2000 s of the
Nov 26 run: the tree grows about as the square root of time, so about 9,000 files of 202-275 kB mean at 3600 s, up
to 1.24 GB per member at 2+1 on 3 members; 30 MB/s of new files plus 173 modifies/s is at most 68 MB/s logical,
34 MB/s per member; compaction runs every 60 s, so two periods of unreclaimed writes are 4.1 GB; 1.24 + 4.1 =
5.34 GB. Plus about 20 % margin: 6 GiB (6.44 GB), so that a refusal means more than 4.1 GB was unreclaimed and not
that the figure was tight (5 GiB would leave 0.03 GB). A correction of the calculation before any run with the
knob, not a figure raised until the run passes; one run. (First estimate, from partly throttled samples: 0.92 +
120 s x 30 MB/s = 4.5 GB.)
At the former 1G writes were refused from about 3100 s (Nov 26). The original ran 720 GiB per member.
out/space.tsv, one line per member every --sample-s (a round that runs long skips ticks: space_series.each_tick):
seconds, member, gc-status data_usage_bytes and pending_estimate, files and bytes in the tree, and what that round took
(the tree walk on mount A plus three gc-status: the sampler's own load). It separates a small fixture from reclaim lag
(space_series.py);
not in the verdict.
Usage: c1_one_host.py --work EMPTY_DIR [--seconds 3600] [--b-delay 60] [--quota 6G] [--sample-s 60]
       [--no-reread] [--rdma-dev HCA --rdma-ip IP]
"""
import json, os, re, subprocess, sys, threading, time
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'v1'))
import common as h  # noqa: E402
from k33_daemons import MGMT  # noqa: E402
from space_series import each_tick  # noqa: E402

a = h.parse(__doc__, lambda p: [p.add_argument('--seconds', type=int, default=3600),
                                p.add_argument('--b-delay', type=int, default=60), p.add_argument('--quota', default='6G'),
                                p.add_argument('--sample-s', type=float, default=60),
                                p.add_argument('--no-reread', action='store_true')])
v = h.Verdicts()
env = h.base_env(a)
c = h.cluster(a, 'k17', [1, 2, 3], env)
W125 = h.ROOT / 'scripts/evidence/w125/w125_concurrent.py'
UNCONVERGED = ('publish-stalled', 'flush-meta', 'report-stuck', 'report-no-progress', 'report-loop', 'report-sync-fail',
               'report-slot-timeout')
SAVE_CAP = 10000  # every mismatching read keeps its bytes
out = a.work / 'out'
out.mkdir()


def tree_size(root):
    n = size = 0
    for d, _, fs in os.walk(root):
        for f in fs:
            try:
                size += os.stat(os.path.join(d, f)).st_size
                n += 1
            except OSError:
                pass   # unlinked or renamed under the walk
    return n, size


def body():
    h.form(c, quota=a.quota)
    A, B = h.Mount(c, 1, 'a'), h.Mount(c, 2, 'b')
    ra, rb = A.path / 'c1', B.path / 'c1'
    done = threading.Event()

    def compact():
        while not done.wait(60):
            subprocess.run([str(MGMT), 'pack-compact', c.ep(1), '64'], capture_output=True, env=env, timeout=120)
    threading.Thread(target=compact, daemon=True).start()

    def sample():
        with open(out / 'space.tsv', 'w', buffering=1) as f:
            f.write('s\tmember\tdata_bytes\tgc_pending\ttree_files\ttree_bytes\tround_s\n')

            def one(_):
                began, rows = time.monotonic(), []
                n, size = tree_size(ra)
                for i in (1, 2, 3):
                    try:
                        text = subprocess.run([str(MGMT), 'gc-status', c.ep(i)], capture_output=True, text=True,
                                              env=env, timeout=30).stdout
                    except subprocess.TimeoutExpired:
                        text = ''
                    used = re.search(r'\bdata_usage_bytes=(\d+)', text)
                    pending = sum(map(int, re.findall(r'\bpending_estimate=(\d+)', text)))
                    rows.append(f'{time.monotonic() - t0:.0f}\t{i}\t{used[1] if used else "-"}\t{pending if used else "-"}'
                                f'\t{n}\t{size}')
                took = time.monotonic() - began
                f.write(''.join(f'{r}\t{took:.1f}\n' for r in rows))
            t0 = time.monotonic()
            each_tick(a.sample_s, done, one)
    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    pa = subprocess.Popen([sys.executable, str(W125), str(ra), str(a.seconds), '--writers', '4', '--readers', '4',
                           '--deleters', '2', '--modifiers', '4', '--writes-log', str(out / 'a.writes'),
                           '--mismatch-dir', str(out / 'mismatch-a'),
                           '--save-cap', str(SAVE_CAP)], stdout=open(out / 'a.txt', 'w'), stderr=subprocess.STDOUT)
    time.sleep(a.b_delay)   # B starts on files A has published (the original's 60 s)
    gone = out / 'b.gone'
    stopped = out / 'a.stopped'  # A's modification windows, under this name only once A's process has exited
    gone_r, gone_w = os.pipe()  # B waits on it: EOF once A has exited and its log is in place (or this process died)
    pb = subprocess.Popen([sys.executable, str(W125), str(rb), str(a.seconds - a.b_delay), '--remote', '--readers', '4',
                           '--deleters', '2', '--deleted-out', str(gone), '--mismatch-dir', str(out / 'mismatch-b'),
                           '--save-cap', str(SAVE_CAP),
                           '--writer-done', str(stopped), '--writer-gone-fd', str(gone_r),
                           *(['--no-final-reread'] if a.no_reread else [])],
                          pass_fds=(gone_r,), stdout=open(out / 'b.txt', 'w'), stderr=subprocess.STDOUT)
    os.close(gone_r)
    rca = pa.wait()
    if (out / 'a.writes').exists():
        os.replace(out / 'a.writes', stopped)
    else:
        stopped.touch()  # A died without its log: B need not wait; the run fails on A's exit code
    os.close(gone_w)
    rcb = pb.wait()
    done.set()
    sampler.join(120)   # off the mount before it closes
    miss = set(filter(None, Path(str(ra) + '.missing').read_text().split('\n'))) if Path(str(ra) + '.missing').exists() else set()
    deleted = set(filter(None, gone.read_text().split('\n'))) if gone.exists() else set()
    again = [g for g in deleted if (ra / g).exists()]
    cross = not (miss - deleted) and not again
    finals = [next((l for l in (out / f'{n}.txt').read_text().splitlines() if l.startswith('final')), 'no final line')
              for n in 'ab']
    clean = all(re.search(r'errors=0\b', f) and re.search(r'mismatch=0\b', f) and re.search(r'verified_bad=0\b', f) for f in finals)
    A.close()   # first: a line written while unmounting counts too
    B.close()
    bad = sorted({json.loads(m.read_text())['name'] for m in out.glob('mismatch-*/*/meta.json')})
    if bad:
        fresh = h.Mount(c, 3, 'fresh')
        for name in bad:
            dst = out / 'settled' / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                dst.write_bytes((fresh.path / 'c1' / name).read_bytes())
            except FileNotFoundError:
                Path(f'{dst}.gone').touch()
            except OSError as e:
                Path(f'{dst}.error').write_text(str(e))
        fresh.close()
    seen, stale = Counter(), []
    for i, text in [(0, A.text()), (0, B.text())] + [(i, c.log(i)) for i in (1, 2, 3)]:
        seen.update({k: text.count(k) for k in UNCONVERGED})
        if i:
            why = Counter(re.findall(r'pub-stale why=([\w-]+)', text))
            stale.append(f'n{i} {text.count("pub-stale")}' + (f' ({", ".join(f"{k} {n}" for k, n in sorted(why.items()))})' if why else ''))
    v.row('K17', rca == 0 and rcb == 0 and clean and cross and not sum(seen.values()),
          f'{a.seconds} s, quota {a.quota}, B final re-read {"off" if a.no_reread else "on"}: A rc={rca} B rc={rcb}; A: {finals[0]}; B: {finals[1]}; A_missing={len(miss)} B_deleted={len(deleted)} '
          f'missing_not_deleted_by_B={len(miss - deleted)} reappeared={len(again)}; '
          f'{" ".join(f"{k}={seen[k]}" for k in UNCONVERGED)}; pub-stale per member (figure): {"; ".join(stale)}')


sys.exit(h.main(body, v, [c]))
