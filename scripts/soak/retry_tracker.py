"""Track one immediate retry of a failed deterministic transaction.

An exact retry is still concurrent workload evidence, not an isolated repro.
Slot reuse alone must never count as a retry.
"""
class RetryTracker:
    def __init__(self):
        self.pending = {}

    def complete(self, worker, seed, slot, profile, signature=None):
        identity = (seed, slot, profile)
        previous = self.pending.pop(worker, None)
        exact_retry = previous is not None and previous[0] == identity
        same_failure = exact_retry and signature is not None and previous[1] == signature
        schedule_retry = signature is not None and not exact_retry
        if schedule_retry:
            self.pending[worker] = (identity, signature)
        return exact_retry, same_failure, schedule_retry
