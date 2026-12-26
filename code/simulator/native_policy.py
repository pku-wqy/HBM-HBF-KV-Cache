"""Eviction admission inside TokenSim-HBF's paged scheduler and SimPy worker.

Use one hybrid worker and a cold Mooncake service per run. The runner reserves
the reusable HBM partition from the native allocator and passes trace-verified
prefix IDs in Request.course_keys, leaving the separate native hash index empty.
"""

from collections import Counter, deque

from TokenSim.config.accelerator_memory import resolve_accelerator_memory_profile
from TokenSim.kv_transfer.connectors import KVConnectorFactory, MooncakeStoreConnector
from TokenSim.kv_transfer.connectors.metadata import ConnectorTransferPlan, KVConnectorMetadata
from TokenSim.mooncake.config import SUPPORTED_CONNECTORS
from TokenSim.mooncake.ssd import OffloadOperation

from src.admission import qualifies
from src.cache import History, Near


class AdmissionBridge:
    def __init__(self, policy, config, lut):
        if policy not in {"always", "resident", "history", "elar", "elar_q"}:
            raise ValueError(f"unknown policy {policy!r}")
        self.policy = policy
        self.config = config
        self.lut = lut
        self.near = Near(config["hbm_slots"])
        self.history = History()
        self.pending = set()
        self.pins = Counter()
        self.events = deque()
        self.free_at = 0.0
        self.last_worker_time = 0.0
        self.count = Counter()
        self.requests = {}
        self.store = None

    def attach(self, connector):
        if self.store is not None:
            raise ValueError("expected exactly one hybrid worker per admission experiment")
        self.store = connector.service.store
        self.hbf = self.store.offload
        self.block_bytes = connector.block_bytes
        self.block_size = connector.block_size
        cfg = connector.service.config
        if self.hbf is None or self.hbf.tier != "hbf" or self.hbf.used_blocks:
            raise ValueError("expected an empty native HBF tier")
        if self.hbf.capacity_blocks != self.config["hbf_slots"]:
            raise ValueError("mismatched physical HBF capacity")
        if self.block_size != self.config["block_tokens"]:
            raise ValueError("trace and native block size differ")
        profile = resolve_accelerator_memory_profile(
            cfg.target_hardware or "H100", cfg.accelerator_memory_preset
        )
        self.hbm_bytes_per_s = profile.bandwidth_tb_s_per_card * 1e12
        self.write_time = self.hbf._write_latency(self.block_bytes)

    def advance(self, now):
        # The one physical I/O lane completes in submission order. A write
        # becomes visible only at its completion. In-flight reads pin victims.
        while self.events and self.events[0][0] <= now:
            _, kind, payload = self.events.popleft()
            if kind == "unpin":
                for key in payload:
                    self.pins[key] -= 1
                    if self.pins[key] == 0:
                        del self.pins[key]
            else:
                self.pending.remove(payload)
                self._complete_write(payload)

    def _complete_write(self, key):
        # Native OffloadTier evicts the head of its LRU; protect keys whose
        # reads are already granted. Unpinned keys retain their relative order.
        if self.pins and self.hbf.used_blocks == self.hbf.capacity_blocks:
            lru = self.hbf._lru
            if next(iter(lru)) in self.pins:
                victim = next((k for k in lru if k not in self.pins), None)
                if victim is None:
                    # Media work was issued but no cache slot can publish it.
                    self.count["pin_reject"] += 1
                    op = OffloadOperation("hbf", 1, self.block_bytes, self.write_time)
                    self.store._record_offload_write(op)
                    return
                lru.move_to_end(victim, last=False)
        op = self.hbf.write(key, 1)
        assert op.blocks == 1 and op.bytes == self.block_bytes
        self.store._record_offload_write(op)
        self.count["far_evictions"] += len(op.evicted_keys)

    def lookup(self, req, now):
        self.advance(now)
        self.last_worker_time = now
        if req.hash_ids or req.output_hash_ids:
            raise ValueError("native hash cache would overlap the reserved reusable HBM partition")
        keys = req.course_keys
        if len(keys) != req.prefill_len // self.block_size:
            raise ValueError("expected one trace ID per complete prompt block")
        near_hits, far_keys = 0, []
        for key in keys:
            if key in self.near.slots:
                near_hits += 1
            elif self.hbf.contains(str(key)):
                far_keys.append(str(key))
            else:
                break
        hit_blocks = near_hits + len(far_keys)
        self.count["ctrl_events"] += min(len(keys), hit_blocks + 1)
        self.count["near_hit_blocks"] += near_hits
        self.count["lookup_attempts"] += 1
        if req.id not in self.requests:
            self.requests[req.id] = {
                "near_hit_blocks": near_hits, "hbf_hit_blocks": len(far_keys),
                "prefix_tokens": hit_blocks * self.block_size,
                "prefill_tokens": req.prefill_len - hit_blocks * self.block_size,
            }
        self.pins.update(far_keys)
        return near_hits, far_keys

    def load_batch(self, plans, now):
        # Local HBM copies overlap the far lane. All requests of this native
        # batch must have their prefix restored before the roofline prefill.
        near_blocks = 0
        far_keys = []
        for plan in plans:
            near_blocks += plan.extra["near_hits"]
            far_keys.extend(plan.extra["far_keys"])
        near_time = near_blocks * self.block_bytes / self.hbm_bytes_per_s
        hbf_wait = 0.0
        if far_keys:
            start = max(now, self.free_at)
            duration = 0.0
            for key in far_keys:
                op = self.hbf.read(key)
                assert op.blocks == 1 and op.bytes == self.block_bytes
                self.store._record_offload_read(op)
                duration += op.latency
            self.free_at = start + duration
            self.events.append((self.free_at, "unpin", far_keys))
            hbf_wait = self.free_at - now
            self.count["read_s"] += duration
            self.count["read_queue_wait_s"] += start - now
        self.count["near_copy_s"] += near_time
        return max(near_time, hbf_wait)

    def publish(self, keys, now):
        self.advance(now)
        self.last_worker_time = now
        use_lut = self.policy in {"elar", "elar_q"}
        hint = 0
        if use_lut and keys:
            hint = self.history.probe(keys[0])
            self.count["table_events"] += 1
            self.count["ctrl_events"] += 1
        for pos, key in enumerate(keys):
            anchor = 0
            if self.policy == "history" and pos % 8 == 0:
                anchor = self.history.probe(key)
                self.count["table_events"] += 1
                self.count["ctrl_events"] += 1
            victim = self.near.access(key, hint, int(pos < 8), anchor)
            self.count["ctrl_events"] += 1
            if victim is not None:
                self._admit(*victim, now)

    def _admit(self, key, slot, now):
        self.count["evictions"] += 1
        self.count["ctrl_events"] += 1
        depth = self.config["write_buffer_slots"]
        pressure = 2 * len(self.pending) >= depth
        if pressure:
            self.count["high_pressure_evictions"] += 1
        if not qualifies(self.policy, slot, self.lut, pressure):
            if self.policy == "elar_q" and pressure and qualifies("elar", slot, self.lut):
                self.count["pressure_filtered"] += 1
            return
        self.count["qualified"] += 1
        key = str(key)
        if self.hbf.contains(key) or key in self.pending:
            self.count["duplicate_suppressed"] += 1
            return
        if len(self.pending) >= depth:
            self.count["queue_reject"] += 1
            return
        self.pending.add(key)
        self.count["max_pending_writes"] = max(self.count["max_pending_writes"], len(self.pending))
        start = max(now, self.free_at)
        self.free_at = start + self.write_time
        self.events.append((self.free_at, "write", key))
        self.count["write_queue_wait_s"] += start - now
        self.count["writes_issued"] += 1

    def summary(self, final_time=None):
        end = self.last_worker_time if final_time is None else final_time
        self.advance(max(end, self.free_at))
        assert not self.pending and not self.pins and not self.events
        stats = self.store.stats
        assert self.count["writes_issued"] == stats.hbf_write_blocks
        fields = ("near_hit_blocks", "ctrl_events", "table_events", "lookup_attempts",
                  "evictions", "qualified", "high_pressure_evictions", "pressure_filtered",
                  "duplicate_suppressed", "queue_reject", "max_pending_writes", "pin_reject",
                  "far_evictions", "read_s", "read_queue_wait_s", "write_queue_wait_s",
                  "near_copy_s", "writes_issued")
        return {
            **{key: self.count[key] for key in fields},
            "requests": len(self.requests), "block_bytes": self.block_bytes,
            "read_blocks": stats.hbf_read_blocks, "read_bytes": stats.hbf_read_bytes,
            "write_blocks": stats.hbf_write_blocks, "write_bytes": stats.hbf_write_bytes,
            "write_s": self.count["writes_issued"] * self.write_time,
            "write_drain_tail_s": max(0, self.free_at - end),
            "hbf_resident_blocks": self.hbf.used_blocks, "hbm_resident_blocks": len(self.near.slots),
        }


class CourseAdmissionConnector(MooncakeStoreConnector):
    name = "CourseAdmissionConnector"
    active_bridge = None

    def __init__(self, config, cache_config=None):
        super().__init__(config, cache_config)
        self.bridge = self.active_bridge
        self.bridge.attach(self)
        self.lookups = {}

    def get_num_new_matched_tokens(self, req, num_computed_tokens):
        if num_computed_tokens:
            raise ValueError("duplicate native prefix reuse")
        near_hits, far_keys = self.bridge.lookup(req, self.simulation_time)
        self.lookups[req.id] = near_hits, far_keys
        return (near_hits + len(far_keys)) * self.block_size

    def build_connector_meta(self, scheduler_output):
        meta = KVConnectorMetadata(connector_name=self.name)
        for req in scheduler_output.preempted:
            meta.preempted_request_ids.append(req.id)
        if not self.lookups:
            return meta
        for req in scheduler_output.scheduled:
            match = self.lookups.pop(req.id, None)
            if match is None:
                continue
            near_hits, far_keys = match
            if near_hits or far_keys:
                meta.loads.append(ConnectorTransferPlan(
                    request_ids=[req.id], blocks=len(far_keys), bytes=len(far_keys) * self.block_bytes,
                    kind="load", tier="hbf", extra={"near_hits": near_hits, "far_keys": far_keys},
                ))
            if req.is_prefill and not req.needs_recompute:
                meta.saves.append(ConnectorTransferPlan(
                    request_ids=[req.id], kind="publish", extra={"course_keys": req.course_keys},
                ))
        return meta

    def start_load_kv(self):
        if not self._metadata.loads:
            return 0.0
        wait = self.bridge.load_batch(self._metadata.loads, self.simulation_time)
        blocks = sum(plan.blocks for plan in self._metadata.loads)
        self.stats.record_transfer(blocks=blocks, bytes_=blocks * self.block_bytes, latency=wait, kind="load")
        return wait

    def wait_for_save(self):
        if self._metadata.saves:
            before = self.bridge.count["writes_issued"]
            for plan in self._metadata.saves:
                self.bridge.publish(plan.extra["course_keys"], self.simulation_time)
            issued = self.bridge.count["writes_issued"] - before
            if issued:
                self.stats.record_transfer(
                    blocks=issued, bytes_=issued * self.block_bytes, kind="save",
                    latency=issued * self.bridge.write_time, blocking_latency=0.0,
                )
        return 0.0


def install(policy, course_cfg, lut):
    """Register the connector before configuring the effective native HBF SKU."""
    cls = CourseAdmissionConnector
    SUPPORTED_CONNECTORS.add(cls.name)
    if cls.name not in KVConnectorFactory.registered_connectors():
        KVConnectorFactory.register_connector(cls.name, cls)
    bridge = AdmissionBridge(policy, course_cfg, lut)
    cls.active_bridge = bridge
    return bridge
