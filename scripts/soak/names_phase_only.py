"""Filename-case operation boundaries; no syscall hooks or fixture ownership.

Use Collector around a coordinator-authorized suite invocation, passing c.env.
The caller retains deadline, process-group, result and fixture ownership.
"""
from deep_phase_only import Collector as PhaseCollector, Summary as PhaseSummary

CASE = 'names_crazy_dirs'
NAME_COUNT = 30  # Checked against the suite by the native regression.
PHASES = ('worker-entry', 'setup', 'setup-complete', 'create-read-list') + tuple(
    '%s-%02d' % (op, i) for i in range(NAME_COUNT)
    for op in ('mkdir', 'write-close', 'read-close', 'list')) + ('remove',) + tuple(
    '%s-%02d' % (op, i) for i in range(NAME_COUNT)
    for op in ('unlink', 'rmdir-retry')) + ('absence-check', 'case-complete')
MAX_RECORDS = 256


def metadata():
    return dict(enabled=True, mode='names-phase-only', host='efs1', service='coverage',
                environment={}, acceptance='attribution-only', rounds=1)


class Summary(PhaseSummary):
    def __init__(self):
        super().__init__(CASE, PHASES, MAX_RECORDS)

    def result(self):
        result = super().result()
        # A prefix proves only which markers arrived, never a stuck syscall.
        events = {r['event'] for r in self.records if r['event'] != 'spawned'}
        result['missing_phase_count'] = len(set(PHASES) - events)
        result['interpretation'] = (
            'Paired adjacent markers measure Python operation regions, including scheduling '
            'and observer overhead. write-close/read-close include open and buffered I/O; '
            'rmdir-retry includes ENOTEMPTY retries and sleeps. A last marker without its '
            'successor is an observed region, not proof of a blocked syscall or RPC cause. '
            'Datagrams may be lost even with zero invalid/overflow counters. '
            'case-complete precedes worker publication and parent cleanup; use suite verdict.')
        return result


class Collector(PhaseCollector):
    summary_factory = Summary
    mode = 'names-phase-only'
