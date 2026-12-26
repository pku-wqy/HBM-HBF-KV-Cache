"""Monitor first missing blocks in an original-rate Always replay (slides 7–8)."""
import argparse
from collections import Counter
from pathlib import Path
import sys

import simulate
from simulate import native_policy


class PrefixMonitor(native_policy.AdmissionBridge):
    def attach(self, connector):
        super().attach(connector)
        self.last_failure = {}
        self.reasons = Counter()
        self.stranded = 0
        evict = self.hbf._evict_lru

        def record_eviction():
            key = evict()
            self.last_failure[key] = "hbf_eviction"
            return key

        self.hbf._evict_lru = record_eviction

    def _admit(self, key, slot, now):
        rejects = self.count["queue_reject"]
        super()._admit(key, slot, now)
        if self.count["queue_reject"] > rejects:
            self.last_failure[str(key)] = "queue_full"

    def lookup(self, req, now):
        first = req.id not in self.requests
        near, far = super().lookup(req, now)
        missing = near + len(far)
        keys = req.course_keys
        if first and missing < len(keys):
            # Read membership only. Do not refresh LRU or issue extra I/O.
            tail = sum(k in self.near.slots or self.hbf.contains(str(k))
                       for k in keys[missing + 1:])
            if tail:
                self.stranded += tail
                self.reasons[self.last_failure.get(str(keys[missing]), "other")] += 1
        return near, far

    def summary(self, end):
        metrics = super().summary(end)
        metrics.update(affected=sum(self.reasons.values()), stranded=self.stranded,
                       first_gap_reason=dict(self.reasons))
        return metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", choices=simulate.run_native.TRACES)
    parser.add_argument("slots", type=int, choices=[32, 512])
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    native_policy.AdmissionBridge = PrefixMonitor
    sys.argv = ["simulate.py", args.trace, "always", str(args.output_dir),
                "--rate", "1", "--buffer-slots", str(args.slots)]
    simulate.main()
