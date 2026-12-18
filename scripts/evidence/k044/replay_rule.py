# K044 offline check (no runs): replays tests/posix/posix_suite.py efs_wait_content as it stands on the landing branch, over the
# samples a cell run kept in its record.json (scripts/evidence/k044/stats_cell.py). The reply per sample is the case directory's
# stats, or the root's when the directory is not indexed (rc 75), as the suite reads it. Poll is the suite's: max query time + .5 s.
# The decision code below mirrors efs_wait_content line for line; the only difference is the reply source.
# Usage: python3 -I replay_rule.py RECORD.json ...   -> one line per run: result, the time it fired, and the publish time
import json, sys

CAP = 5  # EFS_CATALOG_CAP_PERIODS


def replay(rows):
    written = changed = 0.0
    first, latest = {}, {}
    poll = 0.0
    for row in rows:
        t = row['t']
        if row.get('rc') == 0 and row.get('files') == 1 and row.get('bytes') == 1 and row.get('complete'):
            return 'PASS', t, None
        src = row if row.get('rc') == 0 else (row.get('root') if (row.get('root') or {}).get('rc') == 0 else None)
        now = t
        poll = max(poll, row['poll_s'] + .5)
        if src is None:
            continue
        boot, generation, period = src['boot'], src['gen'], src['period_ms'] / 1000
        first.setdefault(boot, generation)
        latest.setdefault(boot, generation)
        if latest[boot] != generation:  # a publish
            publish_build = src['build_ms'] / 1000
            allowance = 2 * (publish_build + poll)
            if now - changed > period + allowance:
                return 'FAIL published-late', t, t
            latest[boot], changed = generation, now
            pub_t = t
        if generation >= first[boot] + 2:
            return 'FAIL two-refreshes', t, None
        if latest[boot] == first[boot] and now - written > CAP * period:
            return 'FAIL no-publish-in-cap', t, None
    return 'NOTRUN-no-content-in-samples', rows[-1]['t'] if rows else 0, None


for path in sys.argv[1:]:
    rec = json.load(open(path))
    rows = rec['rows']
    res, fired, pub = replay(rows)
    pubs = [r['t'] for r in rows if r.get('gen') not in (None, rows[0].get('gen')) and r.get('rc') == 0]
    first_pub = next((r['t'] for r in rows if r.get('rc') == 0 and r.get('gen') != rows[0].get('gen')), None)
    print(json.dumps({'run': path.split('/')[-2],
                      'arm': rec['arm'], 'pair': rec['pair'], 'replayed': res, 'fired_or_pass_t': fired,
                      'first_publish_sample_t': first_pub, 'recorded_advanced_s': rec.get('advanced_s_after_write'),
                      'suite_check_fail_s_old_rule': rec.get('suite_check_fail_s')}))
