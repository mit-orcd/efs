"""Bounded roundtrip regions; caller owns authorization, containment and cleanup."""
from deep_phase_only import Collector as PhaseCollector, Summary as PhaseSummary

CASE = 'names_crazy_roundtrip'
NAME_COUNT = 30
PHASES = ('worker-entry', 'setup', 'setup-complete') + tuple(
    '%s-%02d' % (op, i) for i in range(NAME_COUNT)
    for op in ('write-close', 'read-check')) + ('listdir', 'listdir-check') + tuple(
    'unlink-%02d' % i for i in range(NAME_COUNT)) + ('empty-list-check', 'case-complete')
MAX_RECORDS = 128


class Summary(PhaseSummary):
    def __init__(self):
        super().__init__(CASE, PHASES, MAX_RECORDS)

    def result(self):
        result = super().result()
        events = {r['event'] for r in self.records if r['event'] != 'spawned'}
        result['missing_phase_count'] = len(set(PHASES) - events)
        result['interpretation'] = (
            'Adjacent markers measure Python regions including scheduling and observer '
            'overhead. write-close includes open, buffered write and context exit; '
            'read-check includes open/read/close and the content assertion. listdir '
            'includes set construction. empty-list-check includes both original listdir '
            'calls and the assertion. Missing datagrams or an unmatched last marker are '
            'not proof of a blocked syscall or RPC cause. case-complete precedes result '
            'publication and parent cleanup. Use the unchanged 15s suite verdict; '
            'collector exit does not prove workload cleanup or containment.')
        return result


class Collector(PhaseCollector):
    summary_factory = Summary
    mode = 'roundtrip-phase-only'
