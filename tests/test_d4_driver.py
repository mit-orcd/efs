#!/usr/bin/env python3
"""scripts/d4_progress.py (alpha 1.0 D4 driver): its parsers on canned
efs-mgmt and `.efs/stats` output, and its verdict on synthetic samples with
one negative control per bound, so a wrong parse or a missed bound cannot
turn a cluster run into a false PASS."""
import argparse, importlib.util, json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('d4_progress', root / 'scripts/d4_progress.py')
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)

RAFT = '''node 1 root=1 salt=7 groups=2
  bound kv_mt_bytes=123456 kv_mem_budget=4194304 kv_l0_bytes=2097152 kv_l0_cap=1073741824 kv_apply_deferred=0 admit_busy=0 kv_flushes=4 kv_compactions=2
  leaders group0=node1 group2=node2
  group 0 hosted=1 role=leader leader=0 term=2 commit=900 applied=899 voters=0x7 joint=0 retired=0 last=900 last_term=2 snap=0 rejects_sent=0 proto_drops=0 unapplied=1 max_unapplied=40 busy_sent=0 admit_busy=0 low_capacity=0 campaigns_held=0 capacity_stepdowns=0
  group 2 hosted=1 role=follower leader=1 term=2 commit=700 applied=690 voters=0x7 joint=0 retired=0 last=700 last_term=2 snap=0 rejects_sent=0 proto_drops=0 unapplied=10 max_unapplied=12 busy_sent=0 admit_busy=0 low_capacity=0 campaigns_held=0 capacity_stepdowns=0
'''
b = d.parse_raft_bound(RAFT)
assert b == {'mt': 123456, 'budget': 4194304, 'l0': 2097152, 'l0_cap': 1073741824, 'flushes': 4,
             'compactions': 2, 'unapplied': 10}, b
assert d.parse_raft_bound('node 1 root=1\n') is None

PACK = '''node 1 127.0.0.1:1: leads group(s) 0, summary only, 0 segments; segments=3 live=10 KiB dead=0 KiB holed=0 underfilled=1 compacted_total=5
  backlog group=0 candidates=17 lag_ms=250 counted_ms_ago=10
  packer: passes=9 candidates=40 built=3 files_packed=30 cancelled=0 unindexed=0 backfilled=0 read_errors=0 put_errors=1 admit_errors=0 abandoned=0 busy_passes=0 budget_waits=0 abandon_scanned=0 abandon_actionable=0 abandon_refused=0 base_segments=0 base_files=0
node 2 127.0.0.1:2: leads group(s) 2, summary only, 0 segments; segments=1 live=1 KiB dead=0 KiB holed=0 underfilled=0 compacted_total=2
  backlog group=2 candidates=0 lag_ms=0 counted_ms_ago=3
  packer: passes=4 candidates=4 built=1 files_packed=4 cancelled=0 unindexed=0 backfilled=0 read_errors=2 put_errors=0 admit_errors=0 abandoned=0 busy_passes=0 budget_waits=0 abandon_scanned=0 abandon_actionable=0 abandon_refused=0 base_segments=0 base_files=0
node 3 127.0.0.1:3: leads no group
  packer: passes=0 candidates=0 built=0 files_packed=0 cancelled=0 unindexed=0 backfilled=0 read_errors=0 put_errors=0 admit_errors=0 abandoned=0 busy_passes=0 budget_waits=0 abandon_scanned=0 abandon_actionable=0 abandon_refused=0 base_segments=0 base_files=0
'''
p = d.parse_pack(PACK)
assert p['backlog'] == {0: 17, 2: 0} and p['lag_ms'] == {0: 250, 2: 0}, p
assert p['files_packed'] == 34 and p['compacted'] == 7 and p['put_errors'] == 1 and p['read_errors'] == 2, p
assert p['led'] == {0, 2}, p
assert p['work'] == 1 and p['leaders'] == ['1:0', '2:2'], p
both = d.parse_pack('node 3 h:9: leads group(s) 0 2, queued 8 segments; segments=9 live=1 KiB dead=1 KiB '
                    'holed=40 underfilled=2 compacted_total=7\n')
assert both['work'] == 42 and both['leaders'] == ['3:0 2'] and both['compacted'] == 7, both

STATS = json.dumps({'operation': 'stats', 'snapshot': {
    'boot_id': 1, 'generation': 12, 'pending_changes_at_least': 256, 'pending_age_ms_at_sample': 1500,
    'refresh_error': 0, 'refresh_ms': 60000, 'refresh_overdue': False}})
ix = d.parse_index(STATS)
assert ix == {'boot_id': 1, 'refresh_ms': 60000, 'generation': 12, 'pending': 256, 'pending_age_ms': 1500,
              'pending_age_at_sample_ms': 1500, 'error': 0, 'overdue': False}, ix
# The age now: the sample's age plus the time since the sample (a refresh
# that falls behind keeps an old sample); nothing pending is age 0.
LAG = json.loads(STATS)
LAG['snapshot']['lag_sample_ns'] = 10_000_000_000
assert d.parse_index(json.dumps(LAG), 12_500_000_000)['pending_age_ms'] == 4000
LAG['snapshot']['pending_changes_at_least'] = 0
assert d.parse_index(json.dumps(LAG), 12_500_000_000)['pending_age_ms'] == 0
assert d.rss_kib('Name:\tefs-fuse\nVmRSS:\t  20480 kB\n') == 20480
assert d.rss_kib('Name:\tx\n') is None


def args(**kw):
    a = dict(index_ready_s=60.0, fg_deadline_s=10.0, client_rss_mib=1024.0, server_rss_mib=2048.0, pack_backlog=1000,
             index_age_s=60.0, drain_s=100.0, no_l0_check=False, threads=2, load_s=3.0, working_set=0, fg_set=0,
             plateau_pct=None)
    a.update(kw)
    return argparse.Namespace(**a)


def sample(t, phase, comp=0, mt=5, packed=0, gen=0, backlog=5, age=100, crss=10240, srss=20480,
           data=64 << 20):
    node = {'mt': mt, 'budget': 100, 'l0': 10, 'l0_cap': 1000, 'flushes': comp * 2, 'compactions': comp,
            'unapplied': 1, 'rss_kib': srss, 'data_bytes': data, 'gc_pending': 0}
    return {'t': t, 'phase': phase, 'client_rss_kib': {'/m': crss},
            'nodes': {1: dict(node), 2: dict(node)},
            'pack': {'backlog': {0: backlog, 2: 0}, 'lag_ms': {0: 1, 2: 0}, 'files_packed': packed,
                     'compacted': 0, 'put_errors': 0, 'read_errors': 0, 'led': [0, 2]},
            'index': {'generation': gen, 'pending': 1, 'pending_age_ms': age, 'error': 0, 'overdue': False}}


def run(a=None, edit=None, drained=5.0, bad=()):
    r = d.Run.__new__(d.Run)
    r.a = a or args()
    r.samples = [sample(0, 'before'), sample(1, 'load', comp=1, packed=1, gen=1),
                 sample(2, 'load', comp=2, packed=3, gen=2), sample(3, 'load-end', comp=3, packed=4, gen=3),
                 sample(4, 'drain', backlog=0)]
    r.ops = {'write+fsync 1 MiB': [0.5, 0.7], 'read 1 MiB': [0.1]}
    r.overdue, r.errors, r.stalls = [], [], 0
    r.counts = {'created': 100, 'unlinked': 10, 'create_errors': 0}
    r.live = {f'f{i}': 1 for i in range(90)}
    r.fg_files = {'g0': 1}
    r.members = {1: 'a:1', 2: 'b:2'}
    r.index_ready, r.index_not_ready = 0.5, [0.1]
    r.uncertain = set()
    r.drain = None
    r.lock = __import__('threading').Lock()
    r.t0 = __import__('time').time()
    if edit:
        edit(r)
    return r.verdict(r.samples[0], r.samples[3], drained, list(bad), 0.5)


v, fails, m = run()
assert v == 'PASS' and not fails, fails
assert m['kv_compactions_during_load'] == {1: 2, 2: 2} and m['files_packed_during_load'] == 3, m
assert m['kv_flushes_during_load'] == {1: 4, 2: 4}, m
assert m['index_generations_during_load'] == 2 and m['pack_backlog_max'] == 5, m
assert m['client_rss_mib_max'] == 10.0 and m['server_rss_mib_max'] == 20.0, m


def fails_with(text, **kw):
    v, fails, _ = run(**kw)
    assert v == 'FAIL' and any(text in f for f in fails), (text, fails)


def over(r):
    r.overdue = [('read 1 MiB', 11.2)]
fails_with('foreground operations over', edit=over)


def err(r):
    r.errors = ['read: differs']
fails_with('operation errors', edit=err)


def crss(r):
    r.samples[2]['client_rss_kib']['/m'] = 2 * 1024 * 1024
fails_with('client RSS', edit=crss)


def srss(r):
    r.samples[2]['nodes'][2]['rss_kib'] = 3 * 1024 * 1024
fails_with('server RSS', edit=srss)


def mt(r):
    r.samples[2]['nodes'][1]['mt'] = 101
fails_with('kv_mt_bytes over kv_mem_budget', edit=mt)


def l0(r):
    r.samples[1]['nodes'][1]['l0'] = 1001
fails_with('kv_l0_bytes over kv_l0_cap', edit=l0)


def backlog(r):
    r.samples[2]['pack']['backlog'][0] = 1001
fails_with('pack backlog', edit=backlog)


def age(r):
    r.samples[2]['index']['pending_age_ms'] = 61000
fails_with('index pending age', edit=age)


def nopack(r):
    for s in r.samples:
        s['pack']['files_packed'] = 7
fails_with('packed nothing', edit=nopack)


def noindex(r):
    for s in r.samples:
        s['index']['generation'] = 3
fails_with('never refreshed', edit=noindex)


def nocomp(r):
    for s in r.samples:
        for n in s['nodes'].values():
            n['compactions'] = 3
fails_with('no KV compaction', edit=nocomp)
v, fails, _ = run(a=args(no_l0_check=True), edit=nocomp)
assert v == 'PASS', fails


def noflush(r):
    for s in r.samples:
        for n in s['nodes'].values():
            n['flushes'] = 9
fails_with('no KV memtable flush', edit=noflush)
fails_with('not drained', drained=None)


def unmet(r):
    r.drain = {'unmet': ['index'], 'why': ['index: x', 'pack backlog: y'], 'loop': None}
fails_with('after the load: index: x; pack backlog: y', edit=unmet, drained=None)


def looped(r):
    r.drain = {'unmet': ['compaction progress'], 'why': [], 'loop': 'compaction not progressing (a loop): x'}
fails_with('not progressing (a loop)', edit=looped, drained=None)
fails_with('not exact', bad=['/m/x'])


def never_ready(r):
    r.index_ready = None
fails_with('never answered', edit=never_ready)


# "not indexed yet": tolerated within the initial window (another member's
# catalog may still be missing after one answered), an error past it.
def early_not_ready(r):
    r.not_ready(OSError(61, 'not indexed yet'))
    assert r.index_not_ready == [0.1, 0.0] and not r.errors, (r.index_not_ready, r.errors)
v, fails, m = run(edit=early_not_ready)
assert v == 'PASS' and m['index_not_ready_initial'] == [0.1, 0.0], (fails, m)


def late_not_ready(r):
    r.t0 -= 100
    r.not_ready(OSError(61, 'not indexed yet'))
fails_with('operation errors', edit=late_not_ready)


def unsampled(r):
    for s in r.samples:
        s['client_rss_kib'] = {'/m': None}
fails_with('client RSS', edit=unsampled)


# Fixed working set (tests/test_d4_plateau.py): created == live == threads x
# set, every operation kind ran; net creation or a missing kind fails.
def fixed(r):
    r.counts.update(created=20, overwritten=5, truncated=4, rewritten=3)
    r.live = {f'f{i}': 1 for i in range(20)}
    r.samples[-1]['abandoned'] = 2
v, fails, m = run(a=args(working_set=10), edit=fixed)
assert v == 'PASS' and m['working_set'] == {'files': 20, 'created': 20, 'live': 20, 'populate_s': None,
                                            'overwritten': 5, 'truncated': 4, 'rewritten': 3}, (fails, m)


def abandoned(r):
    fixed(r)
    r.counts.update(overwritten=200, truncated=200, rewritten=200)
    r.samples[-1]['abandoned'] = 31
fails_with('abandoned uploads 31 after 600 rewrites', a=args(working_set=10), edit=abandoned)
def abandoned_ok(r):
    abandoned(r)
    r.samples[-1]['abandoned'] = 30
assert run(a=args(working_set=10), edit=abandoned_ok)[0] == 'PASS'
def abandoned_unknown(r):
    fixed(r)
    del r.samples[-1]['abandoned']
fails_with('abandoned uploads None', a=args(working_set=10), edit=abandoned_unknown)
assert d.parse_abandoned('x\nAbandoned uploads: pending=17 (group 0: 9, group 2: 8); collected=0\n') == 17


def net_creation(r):
    fixed(r)
    r.counts['created'] = 21
    r.live['f20'] = 1
fails_with('net creation', a=args(working_set=10), edit=net_creation)


def no_truncate(r):
    fixed(r)
    r.counts['truncated'] = 0
fails_with('not overwritten, truncated and rewritten', a=args(working_set=10), edit=no_truncate)


# RSS plateau (scripts/rss_plateau.py over the driver's own samples): flat
# over the last third of the load passes, growth over 5 % of the peak fails,
# and samples after the load (drain, verify) do not count.
def flat(r):
    r.samples = [sample(t, 'load', comp=t + 1, packed=t + 1, gen=t + 1, crss=100000 + min(t, 4) * 10000,
                        srss=50000 + min(t, 4) * 1000) for t in range(12)]
    r.samples.append(sample(12.5, 'drain', comp=13, packed=13, gen=13, crss=300000, srss=90000))
v, fails, m = run(a=args(load_s=12.0, plateau_pct=5.0), edit=flat)
assert v == 'PASS', fails
assert [x['verdict'] for x in m['rss_plateau']] == ['PLATEAU'] * 3 and m['rss_plateau'][0]['samples'] == 12, m['rss_plateau']


def growing(r):
    r.samples = [sample(t, 'load', comp=t + 1, packed=t + 1, gen=t + 1, crss=100000 + t * 10000) for t in range(12)]
fails_with('not at a plateau', a=args(load_s=12.0, plateau_pct=5.0), edit=growing)
# Stored data (fixed working set): reclaim behind the rewrites grows the
# nodes' quota usage over the last third; a sawtooth around a level passes.
def space_growing(r):
    fixed(r)
    r.samples = [sample(t, 'load', comp=t + 1, packed=t + 1, gen=t + 1, data=(64 << 20) + t * (8 << 20))
                 for t in range(12)]
    r.samples[-1]['abandoned'] = 0
fails_with('stored data not bounded', a=args(load_s=12.0, plateau_pct=5.0, threads=2, working_set=10),
           edit=space_growing)
def space_saw(r):
    fixed(r)
    r.samples = [sample(t, 'load', comp=t + 1, packed=t + 1, gen=t + 1, data=(64 << 20) + (t % 3) * (4 << 20))
                 for t in range(12)]
    r.samples[-1]['abandoned'] = 0
v, fails, m = run(a=args(load_s=12.0, plateau_pct=5.0, threads=2, working_set=10), edit=space_saw)
assert v == 'PASS', fails
assert [x['verdict'] for x in m['space_plateau']] == ['PLATEAU'] * 2, m['space_plateau']
# The stored-data rule compares peaks: a sawtooth whose slope over the last
# third is positive (a falling tooth before it) is bounded; a ramp is not.
saw = {'d': [(t, 100000 + (t % 10) * 8000 + (40000 if t == 85 else 0)) for t in range(90)]}
row = d.rss_plateau.evaluate_peaks(saw, None, 25.0)[0]
assert row['verdict'] == 'PLATEAU' and d.rss_plateau.evaluate(saw, None, 5.0)[0]['growth_pct'] > 5, row
row = d.rss_plateau.evaluate_peaks({'d': [(t, 20000 + t * 2000) for t in range(90)]}, None, 25.0)[0]
assert row['verdict'] == 'GROWING' and row['growth_pct'] > 25, row
assert d.parse_gc_status('data_usage_bytes=123 removed_fragments=1\ngroup=0 sampled=1 pending_estimate=7 x\n'
                         'group=2 sampled=1 pending_estimate=5 x\n') == {'data_bytes': 123, 'gc_pending': 12}
rows = d.rss_plateau.evaluate({'p': [(t, 1000 + t * 100) for t in range(9)]}, None, 5.0)
assert rows[0]['verdict'] == 'GROWING' and rows[0]['growth_pct'] > 5, rows
rows = d.rss_plateau.evaluate({'p': [(t, 1000 + min(t, 5) * 100) for t in range(9)], 'q': [(0, 1)]}, None, 5.0)
assert [x['verdict'] for x in rows] == ['PLATEAU', 'too few'], rows
# The growth is the least-squares slope over the last third, not its two end
# samples: a flat series that swings +-5 % between samples (efsd returning
# pages to the OS) is a plateau although its end points differ by 9.5 %; a
# steady ramp of 6.9 % over the last third is not.
noisy = {'p': [(t, 100000 + (5000 if t % 2 else -5000)) for t in range(90)]}
row = d.rss_plateau.evaluate(noisy, None, 5.0)[0]
assert row['verdict'] == 'PLATEAU' and row['endpoint_pct'] > 5 and abs(row['growth_pct']) < 2, row
row = d.rss_plateau.evaluate({'p': [(t, 100000 + t * 300) for t in range(90)]}, None, 5.0)[0]
assert row['verdict'] == 'GROWING' and 6 < row['growth_pct'] < 8, row



# The drain's end (K173). One sample a second; the index publishes every 60 s;
# idle compaction runs a 10 s batch every 61 s from `start`, and the packer's
# summary of holed plus underfilled segments is renewed every 30 s.
def drain(n=451, start=None, loop=False, publish=60, backlog_until=60, age_cap=None, quiet_at=None,
          leader_at=None, lost=()):
    out, compacted, work, summary = [], 0, 6000, 6000
    for t in range(n):
        if start is not None and t >= start and (t - start) % 61 < 10:
            compacted += 150
            work -= 0 if loop else 5
        if t % 30 == 0:
            summary = work
        since = t % publish
        # Rows are written all through the drain under compaction; before it
        # the load's last changes are indexed by the publish at 2 x publish.
        quiet = quiet_at is not None and t >= quiet_at and (start is None or t < start)
        age = 0 if quiet else (since * 1000 if age_cap is None else min(since * 1000, age_cap))
        leaders = ['1:0 2'] if leader_at is None or t < leader_at else ['2:0 2']
        ix = None if t in lost else {'boot_id': 7, 'refresh_ms': 60000, 'generation': 10 + t // publish,
                                     'pending': 0 if quiet else 256, 'pending_age_ms': age}
        out.append({'t': t, 'index': ix, 'pack': {
            'backlog': {0: 0 if t >= backlog_until else 9, 2: 0}, 'led': [0, 2], 'leaders': leaders,
            'compacted': compacted, 'work': summary}})
    return out


def drain_end(samples):
    """(second the drain ends or loops at, its state), as Run.run walks them."""
    state = None
    for i in range(1, len(samples) + 1):
        state = d.drain_state(samples[:i])
        # "stopped" closes the age route: never both.
        assert not (state['compaction'] == 'stopped' and state['index'] == 'bounded'), (i, state)
        if state['loop'] or not state['unmet']:
            return samples[i - 1]['t'], state
    return None, state


# Order 1, the index settles first: ends on two zero samples, before compaction.
at, st = drain_end(drain(start=None, quiet_at=116))
assert at == 117 and st['index'] == 'quiet' and st['moved'] == 0 and not st['loop'], (at, st)
at, st = drain_end(drain(start=170, quiet_at=116))
assert at == 117 and st['index'] == 'quiet', (at, st)
# Order 2, compaction starts before the index settles (the failed run's shape):
# never two zeros; ends after two publishes, once the holed count has fallen.
at, st = drain_end(drain(start=111))
assert st['index'] == 'bounded' and not st['loop'] and not st['unmet'] and st['moved'] > 0, (at, st)
assert 120 <= at <= 180 and st['work'][1] < st['work'][0], (at, st)
# Compaction first seen late: the drain waits for the summary to show progress.
at, st = drain_end(drain(start=119))
assert st['moved'] > 0 and 120 <= at <= 180, (at, st)
# A loop: files move, the count never falls. Fails once, long before --drain-s.
at, st = drain_end(drain(start=40, loop=True))
assert st['loop'] and 'not progressing (a loop): holed plus underfilled segments 6000, 6000 at' in st['loop'] and 'compaction progress' in st['unmet'] and at <= 260, (at, st)
# Compaction already running when the load stops, the first summary older than
# the load's last holes (lower than the next one): no loop, the drain ends.
early = drain(start=0)
for s in early[:30]:
    s['pack']['work'] = 100
at, st = drain_end(early)
assert at is not None and not st['loop'] and 120 <= at <= 180, (at, st)
# One batch that never shows a fall is not a loop (nothing keeps moving): the
# bound reports it.
flat = drain(start=111, loop=True)
for s in flat:
    s['pack']['compacted'] = min(s['pack']['compacted'], 1500)
st = d.drain_state(flat[:200])
assert not st['loop'] and st['unmet'] == ['compaction progress'], st
assert 'holed plus underfilled segments 6000, 6000 as first seen, needs a fall of 10' in st['why'][0], st
at, st = drain_end(flat)
assert at is None and not st['loop'] and st['unmet'] == ['index'] and st['compaction'] == 'stopped', (at, st)
# A near-loop: one segment per 150 s while files keep moving is still a loop.
crawl = drain(start=40, loop=True)
for s in crawl:
    s['pack']['work'] = 6000 - s['t'] // 150
at, st = drain_end(crawl)
assert st['loop'] and 'needs a fall of 10 in 150 s' in st['loop'] and at <= 260, (at, st)
# With fewer than 10 left, reaching 0 counts; stopping one short does not.
for left, ends in ((0, True), (1, False)):
    few = drain(start=111, loop=True)
    for s in few:
        s['pack']['work'] = 6 if s['t'] < 150 else left
    at, st = drain_end(few)
    assert (at is not None and at <= 180) is ends and ('compaction progress' in st['unmet']) is not ends, (left, at, st)
# 12 down to 3 is all compaction could do: one fall short of 10, then nothing
# moves. After more than 150 s still, pending 0 twice ends the drain.
def short(quiet=True, again=None):
    out = drain(start=111)
    for s in out:
        s['pack']['compacted'] = min(s['pack']['compacted'], 1500)
        s['pack']['work'] = 12 if s['t'] < 120 else 3
        if again is not None and s['t'] >= again:
            s['pack']['compacted'] += 150
        if quiet and s['t'] >= 130:
            s['index'].update(pending=0, pending_age_ms=0)
    return out
st = d.drain_state(short()[:201])
assert st['unmet'] == ['compaction progress'] and 'needs a fall of 10; last file moved 80 s ago' in st['why'][0], st
at, st = drain_end(short())
assert at == 271 and st['compaction'] == 'stopped' and st['index'] == 'quiet' and not st['loop'], (at, st)
# The same with pending never 0: not drained, and the FAIL names the index.
at, st = drain_end(short(quiet=False))
assert at is None and st['compaction'] == 'stopped' and st['unmet'] == ['index'], (at, st)
def still(r):
    r.drain = st
fails_with('after the load: index: pending 256, needs 0 twice running: compaction last moved a file', edit=still,
           drained=None)
# A move inside the 150 s starts them again (under 75 s after the first
# comparison: later than that is the loop verdict).
at, st = drain_end(short(again=170))
assert at == 321 and st['compaction'] == 'stopped', (at, st)
at, st = drain_end(short(again=250))
assert st['loop'] and 'compaction progress' in st['unmet'] and at <= 261, (at, st)
# Files moved only in the first 30 s (one early batch that stopped): met, the
# drain ends as soon as the pack backlog is 0.
once = drain(start=0)
for s in once:
    s['pack']['compacted'] = min(s['pack']['compacted'], 1500)
    s['index'].update(pending=0, pending_age_ms=0)
at, st = drain_end(once)
assert at == 61 and st['compaction'] == 'no move from 30 s', (at, st)
# Publishing that falls behind (age over 120 s) never settles the index.
late_publish = drain(start=111, publish=130)
assert drain_end(late_publish)[0] is None
st = d.drain_state(late_publish[:126])
assert st['unmet'] == ['index'] and 'pending age 125000 ms over the bound 120000 ms' in st['why'][0], st
# Young ages with one publish only do not either.
at, st = drain_end(drain(n=119, start=40, backlog_until=0))
assert at is None and st['unmet'] == ['index'] and '1 publishes since' in st['why'][0], (at, st)
# Pending never 0, the age bounded, publishes coming, and compaction moves
# nothing: another endless writer. No drain; the bound's FAIL names it.
unexplained = drain()
at, st = drain_end(unexplained)
assert at is None and not st['loop'] and st['unmet'] == ['index'], (at, st)
assert 'compaction has moved no file in the drain' in st['why'][0] and 'pending 256' in st['why'][0], st
def writer(r):
    r.drain = st
fails_with('backlogs not drained within 100.0 s after the load: index: pending 256, needs 0 twice running: '
           'compaction has moved no file', edit=writer, drained=None)
# Nor does compaction that stopped long ago excuse a later writer: one batch
# at the start, publishes every 100 s.
stopped = drain(start=0, publish=100)
for s in stopped:
    s['pack']['compacted'] = min(s['pack']['compacted'], 1500)
at, st = drain_end(stopped)
assert at is None and st['unmet'] == ['index'] and 'last moved a file 441 s ago' in st['why'][0], (at, st)
# Two members answer in turn, each with its own generation, neither moving:
# their difference is no publish.
mixed = drain(start=111, publish=10_000, age_cap=1000)
for s in mixed:
    if s['t'] % 2:
        s['index'].update(boot_id=8, generation=100)
at, st = drain_end(mixed)
assert at is None and st['unmet'] == ['index'] and '0 publishes since' in st['why'][0], (at, st)
# A move before the run of bounded ages does not explain that run: one batch,
# then an age over the bound, then publishes with compaction still.
before = drain(n=190, start=40, backlog_until=0, age_cap=1000)
for s in before:
    s['pack']['compacted'] = min(s['pack']['compacted'], 1500)
before[60]['index']['pending_age_ms'] = 200_000
at, st = drain_end(before)
assert at is None and st['unmet'] == ['index'] and 'last moved a file' in st['why'][0], (at, st)
# A new leader's higher counter is no move.
newlead = drain(leader_at=115)
for s in newlead[115:]:
    s['pack']['compacted'] = 5000
at, st = drain_end(newlead)
assert at is None and 'compaction has moved no file in the drain' in st['why'][0], (at, st)
# A pack group without a leader is not drained, whatever the other reports.
orphan = drain(quiet_at=116)
for s in orphan[100:]:
    s['pack'].update(led=[0], backlog={0: 0}, leaders=['1:0'])
at, st = drain_end(orphan)
assert at is None and st['unmet'] == ['pack backlog'] and 'needs groups [0, 2] led' in st['why'][0], (at, st)
# An unanswered stats sample restarts the two publishes.
assert drain_end(drain(start=111))[0] < 180
at, st = drain_end(drain(start=111, lost=(100,)))
assert at == 180 and st['index'] == 'bounded', (at, st)
# The pack backlog still has to reach 0.
at, st = drain_end(drain(start=111, backlog_until=10_000))
assert at is None and st['unmet'][0] == 'pack backlog' and '{0: 9, 2: 0}' in st['why'][0], (at, st)
# A leader change restarts the compaction comparison after 30 s; the new
# leader's own counter and summary decide.
moved = drain(start=111, leader_at=115)
for s in moved[115:]:
    s['pack']['compacted'] -= moved[115]['pack']['compacted']
at, st = drain_end(moved)
assert at == 145 and st['compaction'] == 'no move from 30 s' and not st['loop'], (at, st)

print('D4 driver: raft-status, pack-compact and .efs/stats parsers; PASS and one negative control per '

      'bound (deadline, errors, client/server RSS, memtable, L0, pack backlog, index age, packing, index, '
      'flush and compaction progress, index readiness, '
      'drain, exact files, fixed working set, abandoned uploads, RSS and stored-data plateau slope), '
      'drain end in both orders of compaction and indexing PASS')
