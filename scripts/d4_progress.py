#!/usr/bin/env python3
"""Alpha 1.0 checklist D4: bounded progress with packing, `.efs` indexing and
KV maintenance all active, against any running EFS cluster.

    scripts/d4_progress.py --mount /mnt/a [--fg-mount /mnt/b] --seed HOST:PORT \
        [--load-s 600] [--threads 16] [--fg-deadline-s 10] [--drain-s 450] \
        [--client-rss-mib 1024] [--server-rss-mib 4096] [--pack-backlog 200000] \
        [--index-age-s 300] [--host ID=SSH_HOST ...] [--out DIR]
    scripts/d4_progress.py --cluster CLUSTER.json --out DIR    (qualify.py plugin)

It writes only inside its own test directory (created under --mount,
removed at the end unless --keep) and asks the cluster read-only questions
(`efs-mgmt raft-status`, `pack-compact` with 0 segments = summary only,
`.efs/stats --json`). It never changes membership, quotas or configuration.

Load: --threads writers create small files (1 B to 8 KiB, under the packing
threshold) in their own directories through --mount for --load-s seconds;
every eighth create also unlinks an older file of the writer's, so the
packer's segments get holes (compaction work) and GC has work. That keeps
the packer, the `.efs` index refresh (every create is a metadata change)
and the KV memtables/L0 compaction busy.

Foreground, through --fg-mount at the same time, in a loop: write and fsync
a 1 MiB file, read an earlier one back exactly, stat and list a load
directory, run `.efs/stats --json`. Every operation must finish within
--fg-deadline-s; an operation still running at the deadline is a FAIL
(recorded as such, never waited out silently).

Fixed working set (--working-set N, the F1 RSS plateau measurement): each
writer creates N files once (every eighth 192–512 KiB, two to four chunks,
never packed; the rest 1 B–8 KiB, packed) and then, for the rest of the
load, overwrites (O_TRUNC), truncates and rewrites, or rewrites in place a
random one of them with a new version; nothing is unlinked and nothing
else is created, so the namespace is fixed while the packer unindexes and
repacks, segments get holes, old generations go to reclaim, the index
refreshes and the KV flushes and compacts. The foreground then rewrites a
ring of --fg-set 1 MiB files instead of new ones. The verdict also needs
created == live == threads × N (no net creation) and every operation kind
to have run; with --plateau-pct P every efs-fuse and efsd RSS must be at a
plateau over the load: the last third grows by at most P % of the peak
(scripts/rss_plateau.py, the same rows in the result's `rss_plateau`), and
every node's stored data (`efs-mgmt gc-status` data_usage_bytes, rows in
`space_plateau`, always reported in this mode) must stay bounded: the last
third's peak at most 25 % above the peak before it (reclaim works in
batches, so the series is a sawtooth). With no net creation, superseded
fragments must be reclaimed as fast as they are made.
The orphan ledger's abandoned uploads (`efs-mgmt status`) after the load
must stay at most 5 % of the rewrites (at least 16).

Sampled every --sample-s (default 1 s) and recorded with the maximum:
- client RSS of the efs-fuse process of each mount (this host, /proc);
- server RSS of every efsd (/proc on this host, or `ps` over ssh through
  --host ID=SSH_HOST, or the cluster description's node hosts);
- per member, from raft-status: kv_mt_bytes against kv_mem_budget and
  kv_l0_bytes against kv_l0_cap (the K22/W23 design bounds), and the
  largest unapplied Raft backlog;
- pack backlog: candidate-index entries per led group and the oldest
  eligible candidate's lag (pack-compact summary), and files_packed;
- index backlog: `.efs/stats` snapshot pending_changes_at_least, the age
  of the oldest unindexed change (pending_age_ms_at_sample plus the time
  since lag_sample_ns; server wall clock, so on real hosts it assumes
  synchronized clocks) and generation. The refresh runs at most once per
  EFS_QUERY_REFRESH_MS (default 60 s), so --index-age-s must exceed it.

Bounds (PASS needs all): every foreground operation within its deadline;
client and server RSS at or below their bounds; kv_mt_bytes <= kv_mem_budget
and kv_l0_bytes <= kv_l0_cap at every sample; pack backlog at or below
--pack-backlog; index pending age at or below --index-age-s. Progress:
during the load files_packed grows, the index generation advances, and some
member completes a KV memtable flush and a compaction (raft-status
kv_flushes/kv_compactions); after the load stops (the foreground then only
reads and queries) the drain ends within --drain-s (drain_state; K173), at a
sample that meets all of:
- pack: both pack groups (0 and 2) have a leader that answers with candidate
  backlog 0, here and in the sample before;
- index: pending changes 0 here and in the sample before, or, only while
  compaction explains the changes (idle pack compaction writes rows for
  hours; compacted_total rose in this run of samples, within the last 150 s),
  an unbroken run of samples with the pending age at most
  max(2 x refresh_ms, refresh_ms + 10 s) in which one member's catalog
  generation advanced twice, so a build that started after the load was
  published. The server restarts the age after each publish, so it bounds how
  stale publishing gets, not one change's exact age. Known limit: this route
  stays open as long as compaction keeps rising, hours on an idle cluster, so
  another endless writer is hidden for the whole run while compaction moves;
- compaction, met one of three ways: no file was compacted from 30 s into the
  drain (after a leader change: from 30 s after it); or
  the segments with holes plus the underfilled ones (pack-compact summary, up
  to 30 s old) fell by at least min(10, their count) from when compaction was
  first seen, 30 s or more into the drain (an older summary may miss the
  load's last holes); or no file was compacted for more than 150 s (stopped or
  idle: the age route above is closed then, so the index needs pending 0
  twice). A leader change holds this back 30 s and starts the comparison
  again.
Compaction that keeps moving files while that count has not fallen so for
150 s (two to three idle batches) is a loop and fails at once. `.efs/stats` answering "not indexed yet"
(the answering member's first catalog not published) is counted and
tolerated within --index-ready-s of the start (initial catalog creation,
D3); any other failure, or that answer later, is an error, and the index
must have answered at least once. Every file the load acknowledged and did not unlink, and
every foreground file, then reads back exactly.

A repeated stall is diagnosed, not tolerated: a foreground operation over
its deadline, or no progress while a backlog is non-zero for --stall-s,
fails the run and saves `efs-mgmt raft-status` and the efs-fuse stacks
(/proc/PID/task/*/stack where readable) to DIR/stall-*.txt.

Result: DIR/d4-result.json and, for qualify.py, DIR/plugin-result.json.
Exit 0 PASS, 1 FAIL, 2 usage or cluster unreachable, 77 NOTRUN (no mount).
"""
import argparse, errno, hashlib, json, os, random, re, shlex, shutil, subprocess, sys, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOTRUN_RC = 77
MIB = 1 << 20
INDEX_BUILD_MS = 10000       # the server's deadline for one catalog build (HOST_QUERY_BUILD_MS)
SUMMARY_S = 30.0             # age limit of the packer's holes/underfilled summary (PK_COUNT_NS)
COMPACT_FLAT_S = 150.0       # more than two idle compaction batches (one per about 61 s)
# Least fall of holed plus underfilled segments per COMPACT_FLAT_S (or all that
# were left). The recorded idle batches each took 46 to 65 off (K173 page).
COMPACT_FALL = 10
PACK_GROUPS = {0, 2}         # both need a leader; efs-mgmt pack-compact warns otherwise
SMALL_MAX = 8192                                  # under the 16 KiB packing payload: packed
LARGE_MIN, LARGE_MAX = 192 * 1024, 512 * 1024     # two to four 128 KiB chunks: never packed

import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location('rss_plateau', Path(__file__).resolve().parent / 'rss_plateau.py')
rss_plateau = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rss_plateau)


# ---- parsing (pure; tests/test_d4_driver.py) -------------------------------

def parse_gc_status(text):
    """`efs-mgmt gc-status` -> {'data_bytes': the node's quota usage, 'gc_pending': GC records its
    led groups still have to hand to the reclaim journals}, or {} when absent."""
    m = re.search(r'\bdata_usage_bytes=(\d+)', text)
    if not m:
        return {}
    return {'data_bytes': int(m.group(1)),
            'gc_pending': sum(int(x) for x in re.findall(r'\bpending_estimate=(\d+)', text))}


SPACE_PEAK_PCT = 25.0  # stored data: last third's peak over the earlier peak (rss_plateau.evaluate_peaks)


def parse_abandoned(text):
    """`efs-mgmt status` -> the orphan ledger's abandoned uploads (D31), or None."""
    m = re.search(r'Abandoned uploads: pending=(\d+)', text)
    return int(m.group(1)) if m else None


def parse_raft_bound(text):
    """`efs-mgmt raft-status` -> {'mt', 'budget', 'l0', 'l0_cap', 'flushes',
    'compactions', 'unapplied'}."""
    m = re.search(r'bound kv_mt_bytes=(\d+) kv_mem_budget=(\d+) kv_l0_bytes=(\d+) kv_l0_cap=(\d+) '
                  r'.*?kv_flushes=(\d+) kv_compactions=(\d+)', text)
    if not m:
        return None
    un = [int(x) for x in re.findall(r'\bunapplied=(\d+)', text)]
    return {'mt': int(m.group(1)), 'budget': int(m.group(2)), 'l0': int(m.group(3)),
            'l0_cap': int(m.group(4)), 'flushes': int(m.group(5)), 'compactions': int(m.group(6)),
            'unapplied': max(un) if un else 0}


def parse_pack(text):
    """`efs-mgmt pack-compact SEED 0` -> {'backlog': {group: n}, 'lag_ms': {group: ms},
    'files_packed': total, 'compacted': total, 'put_errors': total, 'led': set,
    'work': the leaders' holed plus underfilled segments, 'leaders': ['node:groups']}."""
    leaders = re.findall(r'node (\d+) \S+ leads group\(s\)((?: \d+)+),.*? holed=(\d+) underfilled=(\d+) ', text)
    out = {'work': sum(int(h) + int(u) for _, _, h, u in leaders),
           'leaders': [f'{n}:{g.strip()}' for n, g, _, _ in leaders],
           'backlog': {}, 'lag_ms': {}, 'files_packed': 0, 'compacted': 0, 'put_errors': 0,
           'read_errors': 0, 'led': set()}
    for g, n, lag in re.findall(r'backlog group=(\d+) candidates=(\d+) lag_ms=(\d+)', text):
        out['backlog'][int(g)] = int(n)
        out['lag_ms'][int(g)] = int(lag)
        out['led'].add(int(g))
    for k, key in (('files_packed', 'files_packed'), ('put_errors', 'put_errors'),
                   ('read_errors', 'read_errors')):
        out[key] = sum(int(x) for x in re.findall(rf'\b{k}=(\d+)', text))
    out['compacted'] = sum(int(x) for x in re.findall(r'compacted_total=(\d+)', text))
    return out


def parse_index(text, now_ns=None):
    """`.efs/stats --json` stdout -> the snapshot fields D4 samples.
    pending_age_ms is the age of the oldest unindexed change now: the
    server's age at its last lag sample plus the time since that sample
    (lag_sample_ns, CLOCK_REALTIME on the server; the sample is refreshed
    only when the pending count or the overdue state changes, so the age
    at the sample alone hides a refresh that falls behind). 0 when nothing
    is pending."""
    doc = json.loads(text)
    s = doc['snapshot']
    pending = int(s['pending_changes_at_least'])
    at_sample = int(s['pending_age_ms_at_sample'])
    since = 0
    if pending and now_ns is not None and s.get('lag_sample_ns'):
        since = max(0, now_ns - int(s['lag_sample_ns'])) // 1000000
    return {'boot_id': int(s['boot_id']), 'refresh_ms': int(s['refresh_ms']),
            'generation': int(s['generation']), 'pending': pending,
            'pending_age_ms': at_sample + since if pending else 0, 'pending_age_at_sample_ms': at_sample,
            'error': int(s['refresh_error']), 'overdue': bool(s['refresh_overdue'])}


class IndexNotReady(OSError):
    """`.efs/stats` answered "not indexed yet" (ENODATA, exit 75): the
    answering member's first catalog is not published (each member builds
    its own). A bounded, documented refusal while the catalogs are first
    created, an error after that window."""


def rss_kib(status_text):
    m = re.search(r'^VmRSS:\s+(\d+) kB', status_text, re.M)
    return int(m.group(1)) if m else None


VERIFY_THREADS = 8


def payload(name, size):
    out, k = bytearray(), 0
    while len(out) < size:
        out += hashlib.sha256(f'{name}:{k}'.encode()).digest()
        k += 1
    return bytes(out[:size])


# ---- the drain's end (pure; tests/test_d4_driver.py) ------------------------

def _rises(samples):
    """Times of the drain samples where compacted_total rose, on one leader set."""
    out, prev = [], None
    for s in samples:
        p = s['pack']
        if not p or not p['led']:
            continue
        if prev and p['leaders'] == prev['leaders'] and p['compacted'] > prev['compacted']:
            out.append(s['t'])
        prev = p
    return out


def _index_settled(samples):
    """('quiet' | 'bounded', None), or (None, why not) for the last drain sample (module docstring)."""
    last = [s['index'] for s in samples[-2:]]
    if len(last) == 2 and all(ix and ix['pending'] == 0 for ix in last):
        return 'quiet', None
    now = samples[-1]['index']
    if not now:
        return None, 'index: .efs/stats did not answer the last sample'
    bound = max(2 * now['refresh_ms'], now['refresh_ms'] + INDEX_BUILD_MS)
    first = start = None
    for s in reversed(samples):
        ix = s['index']
        if not ix or ix['pending_age_ms'] > max(2 * ix['refresh_ms'], ix['refresh_ms'] + INDEX_BUILD_MS):
            break
        start = s['t']
        if ix['boot_id'] == now['boot_id']:
            first = ix['generation']
    if start is None:
        return None, f'index: pending {now["pending"]}, pending age {now["pending_age_ms"]} ms over the bound {bound} ms'
    # A bounded age counts only while compaction explains the changes. With
    # compaction still, any other endless writer has to stop (pending 0 twice);
    # while it moves, one is hidden (known limit, module docstring).
    t = samples[-1]['t']
    rises = _rises(samples)
    if not rises or rises[-1] < max(start, t - COMPACT_FLAT_S):
        moved = f'last moved a file {round(t - rises[-1], 1)} s ago' if rises else 'has moved no file in the drain'
        return None, (f'index: pending {now["pending"]}, needs 0 twice running: compaction {moved} (a bounded age '
                      f'counts only within {COMPACT_FLAT_S:.0f} s of a move)')
    if now['generation'] - first >= 2:
        return 'bounded', None
    return None, (f'index: pending {now["pending"]}, {now["generation"] - first} publishes since the age was last '
                  f'over {bound} ms or unanswered (needs 2)')


def _compaction(samples):
    """(how settled or None, why not or None, loop text or None, files moved) over the drain samples."""
    moved, leaders, changed = 0, None, None
    prev = anchor = last_rise = work = None
    fell, loop = False, None
    for s in samples:
        p = s['pack']
        if not p or not p['led']:
            continue
        if leaders is not None and p['leaders'] != leaders:
            changed, prev, anchor, last_rise, fell = s['t'], None, None, None, False
        leaders = p['leaders']
        if changed is not None and s['t'] - changed < SUMMARY_S:
            continue                      # a new leader's summary may still be old or empty
        work = p['work']
        if prev is not None and p['compacted'] > prev:
            moved += p['compacted'] - prev
            last_rise = s['t']
            # Early in the drain the summary may predate the load's last holes.
            if anchor is None and s['t'] - samples[0]['t'] >= SUMMARY_S:
                anchor = (s['t'], work)
        prev = p['compacted']
        if anchor is None:
            continue
        if anchor[1] - work >= min(COMPACT_FALL, anchor[1]):
            anchor, fell = (s['t'], work), True
        elif s['t'] - anchor[0] >= COMPACT_FLAT_S and last_rise - anchor[0] >= COMPACT_FLAT_S / 2:
            loop = (f'compaction not progressing (a loop): holed plus underfilled segments {work}, {anchor[1]} '
                    f'at {anchor[0]} s, needs a fall of {min(COMPACT_FALL, anchor[1])} in {COMPACT_FLAT_S:.0f} s; '
                    f'files still moving at {last_rise} s ({moved} moved in the drain)')
            break
    # "stopped" reads the same rises with the opposite comparison as the age
    # route in _index_settled, so the two are never open together.
    t, rises = samples[-1]['t'], _rises(samples)
    how = why = None
    if changed is not None and t - changed < SUMMARY_S:
        why = (f'compaction not progressing: leader changed {round(t - changed, 1)} s ago, '
               f'compared again after {SUMMARY_S:.0f} s')
    elif anchor is None:
        how = 'no move from 30 s'
    elif fell:
        how = 'fell'
    elif rises[-1] < t - COMPACT_FLAT_S:
        how = 'stopped'
    else:
        why = (f'compaction not progressing: holed plus underfilled segments {work}, {anchor[1]} as first seen, needs '
               f'a fall of {min(COMPACT_FALL, anchor[1])}; last file moved {round(t - rises[-1], 1)} s ago, counts as '
               f'stopped after {COMPACT_FLAT_S:.0f} s ({moved} moved in the drain)')
    return how, why, loop, moved


def drain_state(samples):
    """samples: the drain samples so far, oldest first. 'unmet' names what the
    last one still misses (empty: the drain ends here) and 'why' says it with
    the figures compared; 'index' how the index settled, 'loop' a failure that
    ends the drain at once, 'compaction' which of the three ways it is met (or
    None), 'moved' and 'work' (first, last) what compaction did."""
    packs = [s['pack'] for s in samples[-2:]]
    pack_why = None
    if not (len(packs) == 2 and
            all(p and PACK_GROUPS <= set(p['led']) and not any(p['backlog'].values()) for p in packs)):
        counts = [p['backlog'] if p and p['led'] else 'no leader answered' for p in packs]
        pack_why = ('pack backlog: candidates by led group in the last two samples '
                    f'{" then ".join(map(str, counts))} (needs groups {sorted(PACK_GROUPS)} led and 0 in both)')
    index, index_why = _index_settled(samples)
    compaction, compaction_why, loop, moved = _compaction(samples)
    unmet = [(name, why) for name, why in (('pack backlog', pack_why), ('index', index_why),
                                           ('compaction progress', compaction_why)) if why]
    work = [s['pack']['work'] for s in samples if s['pack'] and s['pack']['led']]
    return {'unmet': [name for name, _ in unmet], 'why': [why for _, why in unmet], 'index': index, 'loop': loop,
            'compaction': compaction, 'moved': moved, 'work': [work[0], work[-1]] if work else None}


# ---- cluster access ---------------------------------------------------------

# This harness reads files on the mount in one thread while others start processes, and a fork() that copies it can
# leave old bytes in such a read()'s buffer (K10/W121, K144). Python 3.9 uses posix_spawn() only with close_fds=False,
# a program path that names a directory and no cwd; from 3.10 subprocess uses vfork itself.
NO_COPY = {} if sys.version_info >= (3, 10) else {'close_fds': False}


def start(argv, timeout):
    """Every process start of this harness: argv's output captured, without a copy of the harness."""
    return subprocess.run([shutil.which(argv[0]) or argv[0], *argv[1:]], capture_output=True, text=True,
                          timeout=timeout, **NO_COPY)


class Access:
    def __init__(self, mgmt, seed, hosts):
        self.mgmt, self.seed, self.hosts = mgmt, seed, hosts  # hosts: node id -> ssh host or None

    def run(self, *args, timeout=30):
        try:
            p = start([self.mgmt, *args], timeout)
            return p.returncode, p.stdout + p.stderr
        except subprocess.TimeoutExpired:
            return 124, 'timeout'

    def members(self):
        rc, out = self.run('status', self.seed)
        rows = re.findall(r'^\s+node (\d+): (\S+)\s+(up|DOWN)\b', out, re.M)
        return {int(i): ep for i, ep, st in rows}

    def server_rss(self, node, ep):
        """RSS (KiB) of the efsd listening on ep, on its host."""
        port = ep.rsplit(':', 1)[1]
        host = self.hosts.get(node)
        cmd = "ps -eo rss=,args= | awk -v p=':%s' '/[e]fsd/ && index($0, p) {print $1; exit}'" % port
        try:
            if host and host not in ('local', 'localhost'):
                p = start(['ssh', '-o', 'BatchMode=yes', host, cmd], 20)
            else:
                p = start(['sh', '-c', cmd], 20)
            return int(p.stdout.split()[0]) if p.stdout.split() else None
        except (subprocess.TimeoutExpired, ValueError):
            return None


def fuse_pid(mount):
    """The efs-fuse process serving mount (this host), or None."""
    target = os.path.realpath(mount)
    for d in Path('/proc').iterdir():
        if not d.name.isdigit():
            continue
        try:
            argv = (d / 'cmdline').read_bytes().split(b'\0')
        except OSError:
            continue
        if argv and argv[0].endswith(b'efs-fuse') and any(
                a and os.path.realpath(a.decode(errors='replace')) == target for a in argv[1:]):
            return int(d.name)
    return None


def proc_rss(pid):
    try:
        return rss_kib(Path(f'/proc/{pid}/status').read_text())
    except OSError:
        return None


# ---- the run ----------------------------------------------------------------

class Run:
    def __init__(self, a, access):
        self.a, self.x = a, access
        self.out = Path(a.out)
        self.out.mkdir(parents=True, exist_ok=True)
        tag = f'd4-{os.getpid()}-{int(time.time())}'
        self.dir = Path(a.mount) / tag
        self.fg_dir = Path(a.fg_mount) / tag / 'fg'
        self.stop_load = threading.Event()
        self.stop_all = threading.Event()
        self.lock = threading.Lock()
        self.live = {}          # load file -> size (acknowledged, not unlinked)
        self.fg_files = {}      # foreground file -> size
        self.ver = {}           # file -> version of its last rewrite (working set, foreground ring)
        self.uncertain = set()  # load files whose last rewrite failed: content unspecified, not acknowledged
        self.counts = {'created': 0, 'unlinked': 0, 'create_errors': 0,
                       'overwritten': 0, 'truncated': 0, 'rewritten': 0}
        self.ops = {}           # kind -> [latencies]
        self.create_lat = []    # load create+write+close latencies, seconds (K151: writers must not starve)
        self.overdue = []       # (kind, seconds) over the deadline
        self.errors = []
        self.samples = []
        self.inflight = {}      # thread name -> (kind, start)
        self.stalls = 0
        self.drain = None       # drain_state() at the last drain sample
        self.index_ready = None  # seconds from the start to the first .efs answer
        self.index_not_ready = []  # "not indexed yet" before that, tolerated

    def content(self, key, name, size):
        """The payload of a load or foreground file at its last acknowledged
        version: a stale version never reads exact."""
        v = self.ver.get(name)
        return payload(key if not v else f'{key}#{v}', size)

    # load
    def ws_names(self, t):
        d = self.dir / f'w{t}'
        return [d / f's{k // 1000}' / f'f{k}' for k in range(self.a.working_set)]

    @staticmethod
    def ws_size(rnd, i):
        return rnd.randint(LARGE_MIN, LARGE_MAX) if i % 8 == 7 else rnd.randint(1, SMALL_MAX)

    def populate(self, t):
        """--working-set: writer t's population, created before the timed
        load starts (so the load and its RSS window are rewrites only, and
        a slow host cannot spend the load creating)."""
        rnd = random.Random(1000003 + t)
        for i, name in enumerate(self.ws_names(t)):
            name.parent.mkdir(parents=True, exist_ok=True)
            size = self.ws_size(rnd, i)
            try:
                tc = time.monotonic()
                with open(name, 'wb') as f:
                    f.write(payload(str(name.relative_to(self.dir)), size))
                tc = time.monotonic() - tc
                with self.lock:
                    self.live[name] = size
                    self.counts['created'] += 1
                    self.create_lat.append(tc)
            except OSError as e:
                with self.lock:
                    self.counts['create_errors'] += 1
                    self.errors.append(f'populate create {name}: {e}')

    def writer_fixed(self, t):
        """--working-set: rewrites of the population only."""
        rnd = random.Random(t)
        names = self.ws_names(t)

        def size_of(i):
            return self.ws_size(rnd, i)

        def key_of(name):
            return str(name.relative_to(self.dir))

        k = 0
        while not self.stop_load.is_set():
            i = rnd.randrange(len(names))
            name, op = names[i], k % 3
            with self.lock:
                old = self.live.get(name)
                v = self.ver.get(name, 0) + 1
            if old is None:
                k += 1
                continue
            size = old if op == 2 else size_of(i)
            data = payload(f'{key_of(name)}#{v}', size)
            try:
                if op == 0:
                    # overwrite: O_TRUNC, a new length and content
                    with open(name, 'wb') as f:
                        f.write(data)
                elif op == 1:
                    # truncate to half the old length, then the new content from 0
                    with open(name, 'r+b') as f:
                        os.ftruncate(f.fileno(), old // 2)
                        f.write(data)
                        f.truncate()
                else:
                    # rewrite in place: the same length, new content, no truncation
                    with open(name, 'r+b') as f:
                        f.write(data)
                with self.lock:
                    self.ver[name] = v
                    self.live[name] = size
                    self.uncertain.discard(name)
                    self.counts[('overwritten', 'truncated', 'rewritten')[op]] += 1
            except OSError as e:
                # A failed write leaves the file's content unspecified (old,
                # new or in between): it is no longer acknowledged state, so
                # it leaves the exactness check until a rewrite succeeds.
                # The error itself fails the run.
                with self.lock:
                    self.uncertain.add(name)
                    self.errors.append(f'load {("overwrite", "truncate", "rewrite")[op]} {name}: {e}')
            k += 1

    def create_latency(self):
        lat = sorted(getattr(self, 'create_lat', []))
        return {q: round(lat[min(len(lat) - 1, int(len(lat) * f))], 4)
                for q, f in (('p50', .5), ('p99', .99), ('p999', .999))} if lat else {}

    def writer(self, t):
        if self.a.working_set:
            return self.writer_fixed(t)
        rnd = random.Random(t)
        d = self.dir / f'w{t}'
        d.mkdir(parents=True, exist_ok=True)
        mine, k = [], 0
        while not self.stop_load.is_set():
            sub = d / f's{k // 1000}'
            if k % 1000 == 0:
                sub.mkdir(exist_ok=True)
            name = sub / f'f{k}'
            size = rnd.randint(1, 8192)
            try:
                tc = time.monotonic()
                with open(name, 'wb') as f:
                    f.write(payload(str(name.relative_to(self.dir)), size))
                tc = time.monotonic() - tc
                with self.lock:
                    self.live[name] = size
                    self.counts['created'] += 1
                    self.create_lat.append(tc)
                mine.append(name)
            except OSError as e:
                with self.lock:
                    self.counts['create_errors'] += 1
                    self.errors.append(f'load create {name}: {e}')
            if k % 8 == 7 and len(mine) > 16:
                victim = mine.pop(rnd.randrange(len(mine) - 8))
                try:
                    os.unlink(victim)
                    with self.lock:
                        self.live.pop(victim, None)
                        self.counts['unlinked'] += 1
                except OSError as e:
                    with self.lock:
                        self.errors.append(f'load unlink {victim}: {e}')
            k += 1

    # foreground
    def timed(self, kind, fn):
        me = threading.current_thread().name
        t = time.time()
        with self.lock:
            self.inflight[me] = (kind, t)
        try:
            fn()
        except IndexNotReady as e:
            self.not_ready(e)
        except (OSError, AssertionError, ValueError, subprocess.SubprocessError) as e:
            with self.lock:
                self.errors.append(f'{kind} at {round(time.time() - self.t0, 2)} s: {e}')
        finally:
            dt = time.time() - t
            with self.lock:
                self.inflight.pop(me, None)
                self.ops.setdefault(kind, []).append(dt)
                if dt > self.a.fg_deadline_s:
                    self.overdue.append((kind, round(dt, 2)))

    def foreground(self):
        self.fg_dir.mkdir(parents=True, exist_ok=True)
        ring = self.a.fg_set
        k = 0
        while not self.stop_all.is_set():
            # With a ring the foreground rewrites g0..g(ring-1) in turn, each
            # time a new version, instead of creating g{k}.
            name = self.fg_dir / f'g{k % ring if ring else k}'
            written = min(k, ring) if ring else k
            if self.stop_load.is_set():
                # Drain: no new foreground changes, only reads and queries,
                # so the backlogs measured are background work alone.
                old = self.fg_dir / f'g{random.randrange(written)}' if written else None

                def read_only():
                    with self.lock:
                        size = self.fg_files.get(old)
                    if size is not None:
                        assert old.read_bytes() == self.content(old.name, old, size), f'{old} differs'
                self.timed('read 1 MiB', read_only)
                self.timed('.efs/stats', lambda: self.index_sample(record=False))
                time.sleep(self.a.fg_pause_s)
                continue

            def write():
                v = self.ver.get(name, 0) + 1 if ring else 0
                data = payload(f'{name.name}#{v}' if v else name.name, MIB)
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
                try:
                    off = 0
                    while off < len(data):
                        off += os.write(fd, data[off:])
                    os.fsync(fd)
                finally:
                    os.close(fd)
                with self.lock:
                    self.fg_files[name] = MIB
                    if v:
                        self.ver[name] = v
            self.timed('write+fsync 1 MiB', write)
            if written:
                old = self.fg_dir / f'g{random.randrange(written)}'

                def read():
                    with self.lock:
                        size = self.fg_files.get(old)
                    if size is None:
                        return
                    got = old.read_bytes()
                    assert got == self.content(old.name, old, size), f'{old} differs ({len(got)} B)'
                self.timed('read 1 MiB', read)

            def meta():
                d = self.dir / f'w{k % self.a.threads}'
                if d.exists():
                    os.stat(d)
                    sum(1 for _ in os.scandir(d))
            self.timed('stat+readdir', meta)
            self.timed('.efs/stats', lambda: self.index_sample(record=False))
            k += 1
            time.sleep(self.a.fg_pause_s)

    def index_sample(self, record=True):
        # no cwd (it would copy): the command takes its directory from its own path, wherever it is run from
        p = start([sys.executable, str(Path(self.a.fg_mount) / '.efs' / 'stats'), '--json'],
                  self.a.fg_deadline_s * 3)
        if p.returncode == 75 and 'not indexed yet' in p.stderr:
            raise IndexNotReady(errno.ENODATA, f'.efs/stats: {p.stderr.strip()[:200]}')
        if p.returncode:
            raise OSError(errno.EIO, f'.efs/stats rc={p.returncode}: {p.stderr.strip()[:200]}')
        out = parse_index(p.stdout.strip().splitlines()[-1], time.time_ns())
        with self.lock:
            if self.index_ready is None:
                self.index_ready = time.time() - self.t0
        return out

    def not_ready(self, e):
        """Count an IndexNotReady: tolerated within --index-ready-s of the
        start (initial catalog creation); an error after it."""
        with self.lock:
            t = round(time.time() - self.t0, 2)
            if t <= self.a.index_ready_s:
                self.index_not_ready.append(t)
            else:
                self.errors.append(f'.efs/stats at {t} s (index ready at {self.index_ready} s): {e}')

    # sampling
    def sample(self, phase):
        s = {'t': round(time.time() - self.t0, 2), 'phase': phase}
        s['client_rss_kib'] = {m: proc_rss(pid) for m, pid in self.pids.items()}
        s['nodes'] = {}
        for nid, ep in self.members.items():
            rc, text = self.x.run('raft-status', ep, timeout=20)
            b = parse_raft_bound(text) if rc == 0 else None
            b = dict(b or {}, rss_kib=self.x.server_rss(nid, ep))
            if phase != 'load' or len(self.samples) % 4 == 0:  # three more RPCs: every 4th load sample
                rc, text = self.x.run('gc-status', ep, timeout=20)
                b.update(parse_gc_status(text) if rc == 0 else {})
            s['nodes'][nid] = b
        rc, text = self.x.run('pack-compact', self.x.seed, '0', timeout=30)
        s['pack'] = parse_pack(text) if rc == 0 else None
        if s['pack']:
            s['pack']['led'] = sorted(s['pack']['led'])
        try:
            s['index'] = self.index_sample()
        except IndexNotReady as e:
            s['index'] = None
            s['index_error'] = str(e)[:200]
            self.not_ready(e)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
            s['index'] = None
            s['index_error'] = str(e)[:200]
        with self.lock:
            s['live_files'] = len(self.live)
            s['created'] = self.counts['created']
            now = time.time()
            s['inflight_over'] = [(k, round(now - t, 1)) for k, t in self.inflight.values()
                                  if now - t > self.a.fg_deadline_s]
        self.samples.append(s)
        return s

    def stall_dump(self, why):
        self.stalls += 1
        p = self.out / f'stall-{self.stalls}.txt'
        lines = [f'stall: {why}', f't={time.time() - self.t0:.1f}s']
        for nid, ep in self.members.items():
            lines.append(f'--- raft-status node {nid} {ep}')
            lines.append(self.x.run('raft-status', ep, timeout=20)[1])
        for m, pid in self.pids.items():
            lines.append(f'--- efs-fuse {m} pid {pid}')
            for task in sorted(Path(f'/proc/{pid}/task').glob('*')) if pid else []:
                try:
                    lines.append(f'task {task.name}: ' + (task / 'stack').read_text())
                except OSError:
                    try:
                        lines.append(f'task {task.name}: wchan ' + (task / 'wchan').read_text())
                    except OSError:
                        pass
        p.write_text('\n'.join(lines))

    def run(self):
        self.members = self.x.members()
        if not self.members:
            raise SystemExit(2)
        self.pids = {m: fuse_pid(m) for m in sorted({self.a.mount, self.a.fg_mount})}
        self.t0 = time.time()
        self.dir.mkdir(parents=True)
        if self.a.working_set:
            pop = [threading.Thread(target=self.populate, args=(t,), daemon=True)
                   for t in range(self.a.threads)]
            for p in pop:
                p.start()
            for p in pop:
                p.join()
            self.populate_s = round(time.time() - self.t0, 1)
            self.t0 = time.time()  # the load, its samples and the RSS window start now
        first = self.sample('before')
        writers = [threading.Thread(target=self.writer, args=(t,), name=f'w{t}', daemon=True)
                   for t in range(self.a.threads)]
        fg = threading.Thread(target=self.foreground, name='fg', daemon=True)
        for w in writers:
            w.start()
        fg.start()
        end = time.time() + self.a.load_s
        last_progress, last_key = time.time(), None
        while time.time() < end:
            s = self.sample('load')
            key = (s['pack'] or {}).get('files_packed'), (s['index'] or {}).get('generation')
            if key != last_key:
                last_progress, last_key = time.time(), key
            elif time.time() - last_progress > self.a.stall_s:
                self.stall_dump('no packer or index progress during the load')
                last_progress = time.time()
            if s['inflight_over']:
                self.stall_dump(f'foreground over its deadline: {s["inflight_over"]}')
            time.sleep(self.a.sample_s)
        self.stop_load.set()
        for w in writers:
            w.join(timeout=self.a.fg_deadline_s * 3)
        load_end = self.sample('load-end')
        # Drain: until drain_state says the background work is accounted for.
        t_stop = time.time()
        drained_at, drain = None, []
        while time.time() - t_stop < self.a.drain_s:
            drain.append(self.sample('drain'))
            self.drain = drain_state(drain)
            if self.drain['loop']:
                break
            if not self.drain['unmet']:
                drained_at = time.time() - t_stop
                break
            time.sleep(self.a.sample_s)
        if self.a.working_set and self.samples:
            # The orphan ledger once the load's settles have landed.
            rc, text = self.x.run('status', self.x.seed, timeout=30)
            self.samples[-1]['abandoned'] = parse_abandoned(text) if rc == 0 else None
        self.stop_all.set()
        fg.join(timeout=self.a.fg_deadline_s * 3)
        if fg.is_alive():
            self.overdue.append(('foreground thread', 'still running'))
            self.stall_dump('foreground thread did not finish')
        # Every acknowledged file exact: whole reads through VERIFY_THREADS
        # at once (the live set is hundreds to thousands of small files).
        t = time.time()
        items = [(name, str(name.relative_to(self.dir)), size) for name, size in sorted(self.live.items())
                 if name not in self.uncertain]
        items += [(name, name.name, size) for name, size in sorted(self.fg_files.items())]

        def check(item):
            name, label, size = item
            try:
                return None if name.read_bytes() == self.content(label, name, size) else str(name)
            except OSError as e:
                return f'{name}: {e}'
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(VERIFY_THREADS) as ex:
            bad = [b for b in ex.map(check, items) if b]
        verify_s = time.time() - t
        return self.verdict(first, load_end, drained_at, bad, verify_s)

    def verdict(self, first, load_end, drained_at, bad, verify_s):
        a, fails = self.a, []
        load = [s for s in self.samples if s['phase'] in ('load', 'load-end')]

        def mx(seq):
            seq = [v for v in seq if v is not None]
            return max(seq) if seq else None
        crss = mx(v for s in self.samples for v in s['client_rss_kib'].values())
        srss = mx(n.get('rss_kib') for s in self.samples for n in s['nodes'].values())
        mt_over = [(s['t'], i, n['mt'], n['budget']) for s in self.samples for i, n in s['nodes'].items()
                   if n.get('mt') is not None and n['mt'] > n['budget']]
        l0_over = [(s['t'], i, n['l0'], n['l0_cap']) for s in self.samples for i, n in s['nodes'].items()
                   if n.get('l0') is not None and n['l0'] > n['l0_cap']]
        backlog = mx(sum(s['pack']['backlog'].values()) for s in self.samples if s['pack'])
        index_age = mx(s['index']['pending_age_ms'] for s in load if s['index'])
        # KV maintenance completed during the load, per member (counters
        # since start: the last load sample minus the first one).
        def delta(key):
            out = {}
            for i in self.members:
                seq = [(s['nodes'].get(i) or {}).get(key) for s in load]
                seq = [v for v in seq if v is not None]
                out[i] = seq[-1] - seq[0] if len(seq) > 1 else 0
            return out
        flushes, comps = delta('flushes'), delta('compactions')
        packed = [s['pack']['files_packed'] for s in load if s['pack']]
        gens = [s['index']['generation'] for s in load if s['index']]
        lat = {k: {'n': len(v), 'max_s': round(max(v), 3), 'p50_s': round(sorted(v)[len(v) // 2], 3)}
               for k, v in self.ops.items() if v}
        m = {'load_started_epoch_s': self.t0,
             'fg_ops': sum(len(v) for v in self.ops.values()), 'fg_latency': lat,
             'fg_overdue': self.overdue, 'client_rss_mib_max': crss and round(crss / 1024, 1),
             'server_rss_mib_max': srss and round(srss / 1024, 1),
             'kv_mt_over_budget': mt_over[:10], 'kv_l0_over_cap': l0_over[:10],
             'kv_mt_max': mx(n.get('mt') for s in self.samples for n in s['nodes'].values()),
             'kv_mem_budget': mx(n.get('budget') for s in self.samples for n in s['nodes'].values()),
             'kv_l0_max': mx(n.get('l0') for s in self.samples for n in s['nodes'].values()),
             'kv_l0_cap': mx(n.get('l0_cap') for s in self.samples for n in s['nodes'].values()),
             'raft_unapplied_max': mx(n.get('unapplied') for s in self.samples for n in s['nodes'].values()),
             'kv_flushes_during_load': flushes, 'kv_compactions_during_load': comps,
             'pack_backlog_max': backlog,
             'pack_lag_ms_max': mx(v for s in self.samples if s['pack'] for v in s['pack']['lag_ms'].values()),
             'files_packed_during_load': packed[-1] - packed[0] if len(packed) > 1 else 0,
             'index_generations_during_load': gens[-1] - gens[0] if len(gens) > 1 else 0,
             'index_pending_age_ms_max': index_age, 'drain_s': drained_at and round(drained_at, 1),
             'drain_state': self.drain,
             'index_first_ready_s': self.index_ready and round(self.index_ready, 2),
             'index_not_ready_initial': self.index_not_ready[:20],
             'load_create_latency_s': self.create_latency(),
             'load_created': self.counts['created'], 'load_unlinked': self.counts['unlinked'],
             'load_create_errors': self.counts['create_errors'], 'load_live_files': len(self.live),
             'fg_files': len(self.fg_files), 'verify_s': round(verify_s, 1), 'verify_bad': bad[:20],
             'errors': self.errors[:20], 'error_count': len(self.errors),
             'verify_skipped_failed_last_write': len(self.uncertain),
             'stalls_dumped': self.stalls, 'samples': len(self.samples)}
        if self.overdue:
            fails.append(f'{len(self.overdue)} foreground operations over {a.fg_deadline_s} s: '
                         f'{self.overdue[:5]}')
        if self.errors:
            fails.append(f'{len(self.errors)} operation errors: {self.errors[:3]}')
        if crss is None or crss > a.client_rss_mib * 1024:
            fails.append(f'client RSS {m["client_rss_mib_max"]} MiB (bound {a.client_rss_mib})')
        if srss is None or srss > a.server_rss_mib * 1024:
            fails.append(f'server RSS {m["server_rss_mib_max"]} MiB (bound {a.server_rss_mib})')
        if mt_over:
            fails.append(f'kv_mt_bytes over kv_mem_budget: {mt_over[:3]}')
        if l0_over:
            fails.append(f'kv_l0_bytes over kv_l0_cap: {l0_over[:3]}')
        if m['kv_mt_max'] is None:
            fails.append('raft-status bound line never sampled')
        if backlog is None or backlog > a.pack_backlog:
            fails.append(f'pack backlog {backlog} (bound {a.pack_backlog})')
        if self.index_ready is None:
            fails.append('the .efs index never answered')
        if index_age is None or index_age > a.index_age_s * 1000:
            fails.append(f'index pending age {index_age} ms (bound {a.index_age_s} s)')
        if m['files_packed_during_load'] <= 0:
            fails.append('the packer packed nothing during the load')
        if m['index_generations_during_load'] <= 0:
            fails.append('the .efs index never refreshed during the load')
        if not any(flushes.values()):
            fails.append('no KV memtable flush during the load')
        if not any(comps.values()) and not a.no_l0_check:
            fails.append('no KV compaction during the load')
        if self.drain and self.drain['loop']:
            fails.append(self.drain['loop'])
        elif drained_at is None:
            unmet = '; '.join(self.drain['why']) if self.drain else 'no drain sample'
            fails.append(f'backlogs not drained within {a.drain_s} s after the load: {unmet}')
        if bad:
            fails.append(f'{len(bad)} acknowledged files not exact: {bad[:3]}')
        if self.counts['created'] < a.threads:
            fails.append(f'load created only {self.counts["created"]} files')
        if a.working_set:
            want = a.threads * a.working_set
            ops = {k: self.counts[k] for k in ('overwritten', 'truncated', 'rewritten')}
            m['working_set'] = dict(files=want, created=self.counts['created'], live=len(self.live),
                                    populate_s=getattr(self, 'populate_s', None), **ops)
            if self.counts['created'] != want or len(self.live) != want:
                fails.append(f'working set: {want} files wanted, created {self.counts["created"]}, '
                             f'live {len(self.live)} (net creation)')
            if not all(ops.values()):
                fails.append(f'the working set was not overwritten, truncated and rewritten: {ops}')
            # Rewrites of one writer's own files publish what they upload: an
            # upload abandoned (D31) waits for the mount's session to end, so
            # a steady share of them grows the stored data for the mount's
            # life. A refused unconditional image once abandoned every chunk
            # of each truncating rewrite (about a quarter of the operations).
            ab = next((x['abandoned'] for x in reversed(self.samples) if x.get('abandoned') is not None), None)
            m['abandoned_uploads'] = ab
            bound = max(16, sum(ops.values()) // 20)
            if ab is None or ab > bound:
                fails.append(f'abandoned uploads {ab} after {sum(ops.values())} rewrites (bound {bound}, 5 %)')
        if a.plateau_pct is not None:
            rows = rss_plateau.evaluate(rss_plateau.from_samples(self.samples), a.load_s, a.plateau_pct)
            m['rss_plateau'] = rows
            growing = [r['process'] for r in rows if r['verdict'] != 'PLATEAU']
            if growing or not rows:
                fails.append(f'RSS not at a plateau (the last third of the load grows by more than '
                             f'{a.plateau_pct} % of the peak): {growing or "no samples"}')
        if a.working_set:
            # With no net creation the stored data is bounded too: superseded
            # fragments must be reclaimed as fast as rewrites make them.
            space = rss_plateau.space_from_samples(self.samples)
            rows = rss_plateau.evaluate_peaks(space, a.load_s, SPACE_PEAK_PCT)
            m['space_plateau'] = rows
            m['gc_pending_max'] = mx(sum((b or {}).get('gc_pending', 0) for b in s['nodes'].values())
                                     for s in self.samples if s.get('nodes'))
            growing = [r['process'] for r in rows if r['verdict'] != 'PLATEAU']
            if a.plateau_pct is not None and (growing or not rows):
                fails.append(f'stored data not bounded (the last third of the load peaks more than '
                             f'{SPACE_PEAK_PCT} % above the peak before it): {growing or "no samples"}')
        return ('FAIL' if fails else 'PASS'), fails, m

    def cleanup(self):
        if self.a.keep:
            return
        import shutil
        for d in (self.dir, self.fg_dir.parent):
            shutil.rmtree(d, ignore_errors=True)


def from_cluster(a):
    doc = json.loads(Path(a.cluster).read_text())
    mounts = [m for m in doc.get('mounts', []) if m.get('host', 'local') in ('local', os.uname()[1])]
    if not mounts:
        return None
    a.seed = a.seed or doc['seed']
    a.mount = a.mount or mounts[0]['path']
    a.fg_mount = a.fg_mount or (mounts[1] if len(mounts) > 1 else mounts[0])['path']
    fx = doc.get('fixture', {})
    for k in ('load_s', 'threads', 'fg_deadline_s', 'drain_s', 'client_rss_mib', 'server_rss_mib',
              'pack_backlog', 'index_age_s', 'working_set', 'fg_set'):
        if f'd4_{k}' in fx:
            setattr(a, k, type(getattr(a, k))(fx[f'd4_{k}']))
    if fx.get('d4_plateau_pct') is not None:
        a.plateau_pct = float(fx['d4_plateau_pct'])
    hosts = {}
    for i, n in enumerate(doc.get('nodes', []), 1):
        hosts[i] = n.get('host')
    src = doc.get('source') or (doc.get('sources') or {}).get(os.uname()[1])
    if src and not a.mgmt:
        a.mgmt = str(Path(src) / 'efs-mgmt')
    return hosts


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--cluster')
    p.add_argument('--mount')
    p.add_argument('--fg-mount')
    p.add_argument('--seed')
    p.add_argument('--mgmt')
    p.add_argument('--host', action='append', default=[], help='ID=SSH_HOST for efsd RSS')
    p.add_argument('--out', required=True)
    p.add_argument('--load-s', type=float, default=600.0)
    p.add_argument('--threads', type=int, default=16)
    p.add_argument('--fg-deadline-s', type=float, default=10.0)
    p.add_argument('--fg-pause-s', type=float, default=0.2)
    p.add_argument('--drain-s', type=float, default=450.0)
    p.add_argument('--sample-s', type=float, default=1.0)
    p.add_argument('--stall-s', type=float, default=120.0)
    p.add_argument('--client-rss-mib', type=float, default=1024.0)
    p.add_argument('--server-rss-mib', type=float, default=4096.0)
    p.add_argument('--pack-backlog', type=int, default=200000)
    p.add_argument('--index-age-s', type=float, default=300.0)
    p.add_argument('--index-ready-s', type=float, default=60.0,
                   help='"not indexed yet" is tolerated only this long after the start')
    p.add_argument('--no-l0-check', action='store_true',
                   help='do not require a KV compaction during the load (large memtables, short load)')
    p.add_argument('--working-set', type=int, default=0,
                   help='files per writer, created once and then overwritten, truncated and rewritten '
                        '(no net creation; the F1 plateau measurement)')
    p.add_argument('--fg-set', type=int, default=0,
                   help='foreground 1 MiB files rewritten as a ring instead of created (0: create)')
    p.add_argument('--plateau-pct', type=float, default=None,
                   help='FAIL unless every efs-fuse and efsd RSS is at a plateau: the last third of the '
                        'load grows by at most this share of the peak')
    p.add_argument('--keep', action='store_true')
    a = p.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    def finish(verdict, reason, metrics=None, rc=None):
        doc = {'verdict': verdict, 'reason': reason, 'fixture': {
            'd4_load_s': a.load_s, 'd4_threads': a.threads, 'd4_fg_deadline_s': a.fg_deadline_s,
            'd4_working_set': a.working_set, 'd4_fg_set': a.fg_set, 'd4_plateau_pct': a.plateau_pct},
            'bounds': {'fg_deadline_s': a.fg_deadline_s, 'client_rss_mib': a.client_rss_mib,
                       'server_rss_mib': a.server_rss_mib, 'pack_backlog': a.pack_backlog,
                       'index_age_s': a.index_age_s, 'drain_s': a.drain_s,
                       'kv': 'kv_mt_bytes <= kv_mem_budget, kv_l0_bytes <= kv_l0_cap'},
            'measured': metrics or {}}
        (out / 'plugin-result.json').write_text(json.dumps(doc, indent=1, default=str))
        (out / 'd4-result.json').write_text(json.dumps(doc, indent=1, default=str))
        print(f'D4 progress: {verdict} {reason}')
        return rc if rc is not None else (0 if verdict == 'PASS' else NOTRUN_RC if verdict == 'NOTRUN' else 1)

    hosts = {}
    if a.cluster:
        hosts = from_cluster(a)
        if hosts is None:
            return finish('NOTRUN', 'no mount on this host in the cluster description')
    for h in a.host:
        k, _, v = h.partition('=')
        hosts[int(k)] = v
    a.fg_mount = a.fg_mount or a.mount
    a.mgmt = a.mgmt or str(ROOT / 'efs-mgmt')
    if not a.mount or not a.seed:
        p.error('--mount and --seed (or --cluster) are required')
    if not os.path.ismount(a.mount) or not os.path.ismount(a.fg_mount):
        return finish('NOTRUN', f'{a.mount} or {a.fg_mount} is not a mount')
    r = Run(a, Access(a.mgmt, a.seed, hosts))
    try:
        verdict, fails, metrics = r.run()
    finally:
        (out / 'd4-samples.json').write_text(json.dumps(r.samples, default=str))
        r.cleanup()
    return finish(verdict, '; '.join(fails), metrics)


if __name__ == '__main__':
    sys.exit(main())
