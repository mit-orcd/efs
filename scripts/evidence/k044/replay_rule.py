# K044 offline check (no runs): replays tests/posix/posix_suite.py efs_wait_content as committed, over the samples a cell run kept in its
# record.json (scripts/evidence/k044/stats_cell.py). Each sample's reply is the case directory's stats, or the root's when the directory
# is not indexed (rc 75), as the suite reads it. Poll is the suite's: max query time + .5 s. Samples need build_started_ns and built_ns
# (records made before the field existed lack them and are reported as NOTRUN, not replayed under another rule).
# The decision code mirrors efs_wait_content line for line; the only difference is that the reply comes from the sample.
# Usage: python3 -I replay_rule.py RECORD.json ...   -> one line per run: the verdict, the time, and the first publish
import json, sys

CAP_PERIODS = 5          # EFS_CATALOG_CAP_PERIODS
DEFAULT_PERIOD = 60      # EFS_QUERY_DEFAULT_PERIOD_S


def replay(rows, written=0.0):
    changed = written
    first, latest, start, started_at = {}, {}, {}, {}
    poll = 0.0
    publish_t = None
    for row in rows:
        t = row['t']
        now = t
        src = row if row.get('rc') == 0 else (row.get('root') if (row.get('root') or {}).get('rc') == 0 else None)
        poll = max(poll, row['poll_s'] + .5)
        content = bool(row.get('rc') == 0 and row.get('complete') and row.get('files') == 1 and row.get('bytes') == 1)
        if src is None:
            if now - written > CAP_PERIODS * DEFAULT_PERIOD:
                return 'FAIL no-snapshot-in-cap', t, publish_t
        else:
            if src.get('start') is None or src.get('built') is None:
                return 'NOTRUN no-build-start-field', t, publish_t
            boot, generation, period = src['boot'], src['gen'], src['period_ms'] / 1000
            first.setdefault(boot, generation)
            latest.setdefault(boot, generation)
            if boot not in start:
                start[boot] = src['start']
                if src['start'] > src['built']:
                    started_at[boot] = now
            elif src['start'] != start[boot]:
                start[boot], started_at[boot] = src['start'], now
            if latest[boot] != generation:  # a publish
                publish_build = src['build_ms'] / 1000
                allowance = 2 * (publish_build + poll)
                if now - changed > period + allowance:
                    return 'FAIL published-late', t, t
                seen = started_at.get(boot)
                if seen is not None and seen >= changed and now - seen > allowance:
                    return 'FAIL running-build-over-2x', t, t
                latest[boot], changed = generation, now
                publish_t = t if publish_t is None else publish_t
            if generation >= first[boot] + 2 and not content:
                return 'FAIL two-refreshes', t, publish_t
            seen = started_at.get(boot)
            if (seen is None or seen < changed) and now - changed > period + poll:
                return 'FAIL no-build-started', t, publish_t
        if content:
            return 'PASS', t, publish_t
    return 'NOTRUN no-content-in-samples', rows[-1]['t'] if rows else 0, publish_t


for path in sys.argv[1:]:
    rec = json.load(open(path))
    res, t, pub = replay(rec['rows'])
    print(json.dumps({'run': path.split('/')[-2], 'arm': rec['arm'], 'pair': rec['pair'], 'replayed': res,
                      'verdict_t': t, 'first_publish_t': pub, 'recorded_advanced_s': rec.get('advanced_s_after_write'),
                      'suite_result_recorded': rec.get('suite_result')}))
