"""Run a frozen course policy inside the paper snapshot's native benchmark.main()."""
import argparse
import csv
import gzip
import hashlib
import json
import math
import os
import sys
from collections import Counter
from pathlib import Path


HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
SRC = PROJECT / "third_party/tokensim/source"
CONFIG = HERE / "config"
DEFAULT_OUT = PROJECT / "outputs"
REVISION = "0b8d75184f404ab95b69dc0e003ad5623946db0d"
TRACES = ("conversation", "toolagent")
POLICIES = ("always", "resident", "history", "elar", "elar_q")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def course_inputs(trace, lut_path):
    with (PROJECT / "inputs/training/inputs.csv").open() as stream:
        split = next(row for row in csv.DictReader(stream) if row["trace"] == trace)
    path = PROJECT / "inputs" / "data" / f"{trace}.jsonl"
    if sha256(path) != split["input_sha256"]:
        raise ValueError(f"Original trace hash mismatch: {path}")
    with lut_path.open() as stream:
        lut = [
            {field: int(row[field]) for field in ("address", "admit", "admit_high")}
            for row in csv.DictReader(stream)
            if row["trace"] == trace and row["scenario"] == "main" and row["policy"] == "elar"
        ]
    lut.sort(key=lambda row: row["address"])
    if [row["address"] for row in lut] != list(range(12)):
        raise ValueError(f"Incomplete or overlapping frozen LUT for {trace}")
    system = json.loads((PROJECT / "inputs" / "configs/system.json").read_text())
    system.update(system["profiles"][system["profile"]])
    return path, split, lut, system


def run(options):
    if REVISION not in (SRC.parent / "REVISION").read_text():
        raise ValueError("Unexpected source snapshot")
    sys.path[:0] = [str(SRC), str(PROJECT)]
    os.environ.setdefault("MPLCONFIGDIR", str(PROJECT / "outputs/.mpl"))
    os.chdir(SRC)
    import benchmark
    import numpy as np
    import simpy
    from TransformerRoofline.roofline import Model
    from TokenSim.llm.llm_engine import LLMWorker, CacheConfig
    from native_policy import install as install_policy

    trace, policy = options.trace, options.policy
    trace_path, split, lut, system = course_inputs(trace, options.lut)
    if options.buffer_slots is not None:
        system["write_buffer_slots"] = options.buffer_slots
    start = int(split["test_first_index_zero_based"])
    full_count = int(split["test_requests"])
    count = options.limit or full_count
    if count > full_count or count <= 0:
        raise ValueError(f"Request count must be within [1,{full_count}]")
    folder = options.output_dir / ("full" if count == full_count else f"first-{count}") / trace / policy
    folder.mkdir(exist_ok=True, parents=True)
    bridge = install_policy(policy, system, lut)
    if not options.no_decode_memo:
        from decode_memo import install
        install()

    # Extend the native model dictionary using its own configuration class.
    # Hardware arithmetic, calibration and all SimPy event scheduling stay native.
    native_roofline = benchmark.TransformerRoofline
    model = Model(json.loads((CONFIG / "roofline_model.json").read_text()))

    def configured_roofline(*args, **kwargs):
        roofline = native_roofline(*args, **kwargs)
        roofline.models = dict(roofline.models)
        roofline.models[model.Name] = model
        return roofline

    benchmark.TransformerRoofline = configured_roofline
    import TokenSim.llm.llm_engine as native_engine

    # Reserve the reusable 3-GiB partition and the 32-block asynchronous write
    # buffer from the native HBM pool before constructing the paged scheduler.
    reserved = system["hbm_slots"] + system["write_buffer_slots"]

    class PartitionedCacheConfig(CacheConfig):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.num_gpu_blocks = int(self.num_gpu_blocks) - reserved
            assert self.num_gpu_blocks > 0

    native_engine.CacheConfig = PartitionedCacheConfig
    native_requests = benchmark.get_requests

    def load_requests(*args, **kwargs):
        requests, inputs, outputs = native_requests(*args, **kwargs)
        assert len(requests) == count
        for i, req in enumerate(requests):
            assert req.id == i
            # FAST'25 identities cover 512 tokens. Only a published complete
            # block can be reused. The overlapping native GPU-only hash index
            # receives no keys; the paged active-KV allocator still runs.
            full = req.prefill_len // system["block_tokens"]
            assert full <= len(req.hash_ids) <= math.ceil(req.prefill_len / system["block_tokens"])
            req.course_keys = tuple(req.hash_ids[:full])
            req.hash_ids = []
            req.output_hash_ids = []
        return requests, inputs, outputs

    benchmark.get_requests = load_requests
    native_dynamic_batch = LLMWorker.dynamic_batch
    busy = Counter()

    def instrument_batch(worker, requests):
        first = requests[0]
        phase = "recompute" if first.needs_recompute else ("prefill" if first.is_prefill else "decode")
        seconds = native_dynamic_batch(worker, requests)
        busy[phase] += seconds
        return seconds

    LLMWorker.dynamic_batch = instrument_batch
    args = argparse.Namespace(
        sim_time=None, qps=1.0, batching="paged-attn", distribution="uniform",
        request_count=count, prefill_mean_len=None, prefill_range_len=None,
        decode_mean_len=None, decode_range_len=None, decode_len_distribution="uniform",
        block_size=system["block_tokens"], model_config_path=str(CONFIG / "model.json"),
        cluster=str(CONFIG / "cluster.json"), kv_transfer_config=str(CONFIG / "hbf2.json"),
        prefill_worker_pool_type="round_robin", decode_worker_pool_type="least_gpu_memory",
        max_parallem_sum=system["max_active"], max_occupy_ratio=1.0, tensor_parallel_size=1,
        pipeline_parallel_size=1, data_parallel_size=1, random_seed=1, verbose="simple",
        program_id=0, results_path=str(folder), dataset_path=str(trace_path),
        dataset_skip_count=start, trace_timestamp_scale=0.001 / options.rate, trace_target_qps=None,
        workload_type="qwen_jsonl", latency_backend="roofline",
    )
    write_json(folder / "settings.json", dict(
        trace=trace, policy=policy, source_snapshot=REVISION,
        trace_sha256=split["input_sha256"], split=split, records=count,
        frozen_lut=lut, lut_source=str(options.lut.relative_to(PROJECT)) if options.lut.is_relative_to(PROJECT) else str(options.lut),
        lut_sha256=sha256(options.lut), native_args={k: (str(Path(v).relative_to(PROJECT)) if isinstance(v, str) and Path(v).is_relative_to(PROJECT) else v) for k,v in vars(args).items()},
        config_sha256={p.name: sha256(p) for p in sorted(CONFIG.glob("*.json"))},
        code_sha256={p.name: sha256(p) for p in (HERE / "run_native.py", HERE / "native_policy.py", HERE / "decode_memo.py") if p.exists()},
        simpy=simpy.__version__, python=sys.version, decode_memo=not options.no_decode_memo,
        hbm_reuse_slots=system["hbm_slots"], hbm_write_buffer_slots=system["write_buffer_slots"],
        file_row_base=0, cache_on_first_test_request="cold",
    ))
    upstream_check = benchmark.check_results

    def capture(args, requests, engine, model_config, cluster, duration, request_count,
                prefill_lens, decode_lens, simulator_wall_time):
        if len(requests) != count or any(not req.is_done for req in requests):
            raise RuntimeError(f"Completed only {sum(req.is_done for req in requests)} / {count}")
        worker, = engine.workers
        profile = engine.effective_hardware_profile
        assert profile["accelerator_memory_preset"] == "HBF2" and profile["worker_count"] == 1
        assert profile["memory_type"] == "HBM3e" and profile["capacity_gib_per_card"] == 48
        assert worker.connector.block_bytes == 6 * 2**20
        assert worker.cache_config.local_kv_heads == 2 and worker.cache_config.head_dim == 64
        assert worker.cache_config.num_layers_per_rank == 24
        assert not worker.scheduler.block_manager.kv_cache_manager._cache
        counters = bridge.summary(duration)
        upstream_check(args, requests, engine, model_config, cluster, duration, request_count,
                       prefill_lens, decode_lens, simulator_wall_time)
        original = folder / f"result_{args.qps}.json"
        original.replace(folder / "native.json")
        rows = []
        for r in requests:
            row = dict(bridge.requests[r.id])
            row.update(source_row=start+r.id, arrival_s=r.arrival_at,
                       input_tokens=r.prefill_len, output_tokens=r.decode_len,
                       ttft_s=r.prefill_latency, e2e_s=r.total_time,
                       cached_tokens=r.prefill_len-r.prefill_compute_len)
            rows.append(row)
        with gzip.open(folder / "requests.csv.gz.tmp", "wt", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)
        (folder / "requests.csv.gz.tmp").replace(folder / "requests.csv.gz")
        ttft = np.array([r.prefill_latency for r in requests])
        e2e = np.array([r.total_time for r in requests])
        assert np.all(ttft > 0) and np.all(e2e >= ttft)
        assert math.isclose(max(r.arrival_at + r.total_time for r in requests), duration, abs_tol=1e-7)
        result = dict(counters)
        result.update(
            trace=trace, policy=policy, requests=count, start_source_row=start,
            simulated_s=duration, simulation_wall_s=simulator_wall_time, completed=count,
            bytes_per_block=worker.connector.block_bytes,
            active_kv_capacity_blocks=worker.scheduler.block_manager.num_total_gpu_blocks,
            offered_req_s=(count-1)/requests[-1].arrival_at if requests[-1].arrival_at else None,
            req_s=count/duration, output_tokens_s=sum(decode_lens)/duration,
            input_tokens=sum(prefill_lens), output_tokens=sum(decode_lens),
            cached_tokens=sum(r.prefill_len-r.prefill_compute_len for r in requests),
            ttft_p50_s=float(np.percentile(ttft, 50)), ttft_p95_s=float(np.percentile(ttft, 95)),
            e2e_p50_s=float(np.percentile(e2e, 50)), e2e_p95_s=float(np.percentile(e2e, 95)),
            prefill_busy_s=busy["prefill"], decode_busy_s=busy["decode"],
            recompute_busy_s=busy["recompute"], gpu_forward_busy_s=sum(busy.values()),
            requests_over_model_context=sum(r.prefill_len+r.decode_len > model.Max_Token for r in requests),
            max_context=max(r.prefill_len+r.decode_len for r in requests),
        )
        assert result["gpu_forward_busy_s"] <= duration + 1e-7
        native = json.loads((folder / "native.json").read_text())
        assert np.isclose(native["prefill_time"]["p50"], result["ttft_p50_s"])
        assert np.isclose(native["request_time"]["p50"], result["e2e_p50_s"])
        write_json(folder / "metrics.json", result)
        print(f"Completed {trace} {policy}: {count} requests, P95 TTFT {result['ttft_p95_s']:.6f}s")

    benchmark.check_results = capture
    benchmark.main(args)
