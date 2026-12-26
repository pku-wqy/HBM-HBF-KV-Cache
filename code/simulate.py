"""Single simulation in a fresh process. No changes to the upstream engine."""
from collections import OrderedDict
from pathlib import Path
import argparse
import sys

ROOT = CODE = Path(__file__).resolve().parent
sys.path[:0] = [str(CODE/p) for p in ("simulator", "third_party/tokensim/source", ".")]
import run_native
import native_policy
from src.admission import qualifies

class Dual(native_policy.AdmissionBridge):
    def attach(self, connector):
        super().attach(connector)
        assert self.config["write_buffer_slots"] == 32 and self.hbf.capacity_blocks == 8192
        self.parent = {}
        self.recent, self.hot = OrderedDict(), OrderedDict()
        self.cap = self.hbf.capacity_blocks // 4
        physical_read = self.hbf.read

        def read(key):
            op = physical_read(key)
            if key in self.hot:
                self.hot.move_to_end(key)
            else:
                del self.recent[key]
                self.hot[key] = None
                if len(self.hot) > self.cap:
                    oldest, _ = self.hot.popitem(last=False)
                    self.recent[oldest] = None
            return op
        self.hbf.read = read

    def present(self, key):
        return (key in self.near.slots or self.hbf.contains(str(key))
                or str(key) in self.pending)

    def publish(self, keys, now):
        self.advance(now)
        self.last_worker_time = now
        hint = 0
        if keys and self.policy == "hit_hint21":
            # Probe before publishing any block. Short requests use the first full block.
            hint = int(self.present(keys[min(1, len(keys)-1)]))
            self.count["anchor_queries"] += 1
        elif keys and self.policy == "dual_q20":
            hint = self.history.probe(keys[0])
            self.count["table_events"] += 1
        for pos, key in enumerate(keys):
            victim = self.near.access(key, hint, int(pos < 8))
            self.parent[key] = keys[pos-1] if pos else None
            if victim:
                self._admit(*victim, now)
        assert len(self.parent) == len(self.near.slots)

    def _admit(self, key, slot, now):
        parent = self.parent.pop(key)
        if parent is not None and not self.present(parent):
            self.count["parent_skip"] += 1
            self.count["evictions"] += 1
            return
        q = len(self.pending)
        if self.policy == "hit_hint21":
            keep = slot[0] > 0 or slot[1] or q < 21
        elif self.policy == "dual_q20":
            keep = qualifies("elar_q", slot, self.lut, q >= 20)
        else:
            keep = True
        if not keep:
            self.count["value_skip"] += 1
            self.count["evictions"] += 1
            return
        # Use the unchanged native deduplication, queue and I/O lane.
        mode, self.policy = self.policy, "always"
        try:
            super()._admit(key, slot, now)
        finally:
            self.policy = mode

    def _complete_write(self, key):
        if self.hbf.used_blocks == self.hbf.capacity_blocks:
            victim = next((k for k in self.recent if k not in self.pins), None)
            if victim is None:
                self.count["pin_reject"] += 1
                op = native_policy.OffloadOperation("hbf",1,self.block_bytes,self.write_time)
                self.store._record_offload_write(op)
                return
            del self.recent[victim]
            self.hbf._remove_existing(victim)
            self.count["far_evictions"] += 1
        super()._complete_write(key)
        self.recent[key] = None
        assert len(self.recent)+len(self.hot) == self.hbf.used_blocks

    def summary(self, end):
        result = super().summary(end)
        result.update({k:self.count[k] for k in ("parent_skip","value_skip","anchor_queries")})
        return result

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("trace", choices=run_native.TRACES)
    parser.add_argument("policy", choices=("always","elar_q","dual","dual_q20","hit_hint21"))
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--rate", choices=(0.5, 1.0), type=float, default=0.5,
                        help="Fraction of original arrival rate (default 0.5)")
    parser.add_argument("--buffer-slots", type=int, default=None,
                        help="Override the write buffer size for Always diagnostics")
    args = parser.parse_args()
    if args.buffer_slots is not None and (args.buffer_slots < 1 or args.policy != "always"):
        parser.error("--buffer-slots requires Always and a positive number of blocks")
    args.output_dir = args.output_dir.resolve()
    args.lut = ROOT/"inputs/training/lut.csv"
    args.no_decode_memo = False
    if args.policy not in ("always","elar_q"):
        # Only replace the bridge in this worker process.
        class Selected(Dual):
            def __init__(self, mode, config, lut):
                super().__init__("always",config,lut)
                self.policy = mode
        native_policy.AdmissionBridge = Selected
    run_native.run(args)

if __name__ == "__main__":
    main()
