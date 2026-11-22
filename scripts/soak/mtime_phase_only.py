"""Mtime-specific phases on the existing bounded datagram collector.

No process, mount, fixture, deadline or cleanup ownership. A coordinator must
retain those using the existing lease/containment machinery before live use.
"""
from deep_phase_only import Collector as PhaseCollector, Summary as PhaseSummary

CASE = 'mtime_monotonic_many_writes'
ITERATIONS = 80
OPERATIONS = ('open', 'write', 'context-close', 'stat', 'check')
PHASES = ('worker-entry', 'setup', 'setup-complete', 'initial-write-close',
          'initial-stat') + tuple('%s-%02d' % (op, i) for i in range(ITERATIONS)
                                  for op in OPERATIONS) + ('case-complete',)
MAX_RECORDS = 512


class Summary(PhaseSummary):
    def __init__(self):
        super().__init__(CASE, PHASES, MAX_RECORDS)

    def result(self):
        result = super().result()
        events = {r['event'] for r in self.records if r['event'] != 'spawned'}
        result['missing_phase_count'] = len(set(PHASES) - events)
        # Only adjacent, identity-joined endpoints count. A missing marker
        # cannot turn a multi-operation gap into a measured close or stat.
        groups = ('setup', 'initial-write-close', 'initial-stat') + OPERATIONS
        totals = {op: dict(count=0, total_ns=0, max_ns=0) for op in groups}
        for interval in result['intervals']:
            phase = interval['start']
            op = phase.rsplit('-', 1)[0] if phase[-2:].isdigit() else phase
            if op in totals:
                row = totals[op]
                row['count'] += 1
                row['total_ns'] += interval['duration_ns']
                row['max_ns'] = max(row['max_ns'], interval['duration_ns'])
        result['timings'] = totals
        result['interpretation'] = (
            'Python regions include scheduling and observer overhead. open includes '
            'context entry; write is buffered and need not issue a syscall; context-close '
            'includes buffer flush and context exit, not just close(2) or FUSE FLUSH. '
            'Initial wr remains one combined open/write/context-close region. '
            'Only paired adjacent markers measure durations; datagrams can be lost. '
            'The last marker is not proof of a blocked syscall or an RPC cause. '
            'case-complete follows all 80 monotonicity checks, but precedes result '
            'publication and parent cleanup. Use the unchanged 15s suite verdict; '
            'collector exit does not prove workload cleanup or containment.')
        return result


class Collector(PhaseCollector):
    summary_factory = Summary
    mode = 'mtime-phase-only'
