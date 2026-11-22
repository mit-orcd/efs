"""Listing-case attribution on the existing bounded datagram collector.

The coordinator owns authorization, deadline, process containment and cleanup.
No live launch wiring or syscall hooks.
"""
from deep_phase_only import Collector as PhaseCollector, Summary as PhaseSummary

CASE = 'dir_readdir_listing'
FILE_COUNT = 50
PHASES = ('worker-entry', 'setup', 'setup-complete') + tuple(
    'write-close-%02d' % i for i in range(FILE_COUNT)) + (
    'listdir', 'listdir-check', 'ls-launch-wait', 'ls-check', 'case-complete')
MAX_RECORDS = 128


class Summary(PhaseSummary):
    def __init__(self):
        super().__init__(CASE, PHASES, MAX_RECORDS)

    def result(self):
        result = super().result()
        events = {r['event'] for r in self.records if r['event'] != 'spawned'}
        result['missing_phase_count'] = len(set(PHASES) - events)
        result['interpretation'] = (
            'Adjacent paired markers measure Python regions including scheduling and '
            'observer overhead. Each write-close includes wr open, buffered write and '
            'context exit; it does not isolate close(2) or FUSE FLUSH. listdir includes '
            'set construction. ls-launch-wait includes shell launch, output capture, '
            'wait and sh return-code check, not separate spawn and wait timings. '
            'listdir-check and ls-check retain the original exact-set assertions. '
            'Missing datagrams and a last marker are not proof of a blocked syscall '
            'or RPC cause. case-complete precedes result publication and cleanup. '
            'Use the unchanged 15s suite verdict; collector exit proves neither '
            'workload cleanup nor containment.')
        return result


class Collector(PhaseCollector):
    summary_factory = Summary
    mode = 'listing-phase-only'
