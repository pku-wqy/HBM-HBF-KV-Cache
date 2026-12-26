"""Reproduce or verify the two TokenSim-HBF experiments in final.pptx."""
import argparse
import csv
import gzip
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def read_reference(name):
    with (ROOT / "results" / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


def run_one(script, *args):
    env = dict(os.environ, MPLBACKEND="Agg", OMP_NUM_THREADS="1",
               OPENBLAS_NUM_THREADS="1", PYTHONDONTWRITEBYTECODE="1")
    subprocess.run([sys.executable, str(ROOT / script), *map(str, args)],
                   cwd=ROOT, check=True, env=env)


def validate_row(ref, actual):
    if len(ref) != len(actual):
        raise ValueError("Unexpected column count")
    for key, value in zip(ref, actual):
        if isinstance(value, str):
            ok = key == value
        else:
            ok = math.isclose(float(key), value, rel_tol=0, abs_tol=1e-6)
        if not ok:
            raise ValueError(f"{actual[:2]}: expected {key}, got {value}")
    print("PASS", *actual[:2], flush=True)


def strategy(folder, ref, execute):
    trace, policy = ref[:2]
    if execute:
        run_one("simulate.py", trace, policy, folder, "--rate", 0.5)
    location = folder / "full" / trace / policy
    m = json.loads((location / "metrics.json").read_bytes())
    settings = json.loads((location / "settings.json").read_bytes())["native_args"]
    with gzip.open(location / "requests.csv.gz", "rt") as f:
        requests = list(csv.DictReader(f))
    p95 = statistics.quantiles([float(r["ttft_s"]) for r in requests],
                               n=100, method="inclusive")[94]
    tokens = sum(int(r["input_tokens"]) for r in requests)
    hits = sum(int(r["cached_tokens"]) for r in requests)
    writes, reads = m["write_blocks"], m["read_blocks"]
    if (settings["trace_timestamp_scale"] != 0.002 or len(requests) != m["completed"]
            or sum(int(r["hbf_hit_blocks"]) for r in requests) != reads
            or m["write_bytes"] != writes * 6 * 2**20):
        raise ValueError(f"Inconsistent request or block counts in {location}")
    return [m["trace"], m["policy"], len(requests), writes, m["write_bytes"] / 2**30,
            100 * hits / tokens, p95, reads, 100 * reads / writes,
            m["offered_req_s"], settings["max_parallem_sum"]]


def gaps(folder, ref, execute):
    trace, size = ref[:2]
    location = folder / ("d" + size)
    if execute:
        run_one("diagnose.py", trace, size, location)
    base = location / "full" / trace / "always"
    m = json.loads((base / "metrics.json").read_bytes())
    settings = json.loads((base / "settings.json").read_bytes())
    if settings["native_args"]["trace_timestamp_scale"] != 0.001:
        raise ValueError("Expected original trace arrival rate")
    reasons = m["first_gap_reason"]
    return [m["trace"], settings["hbm_write_buffer_slots"], m["completed"],
            m["write_blocks"], m["read_blocks"], m["queue_reject"],
            m["max_pending_writes"], m["affected"], reasons.get("queue_full", 0),
            reasons.get("hbf_eviction", 0)]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("experiment", choices=["main", "gaps", "smoke"])
    cli.add_argument("--output", type=Path, default=ROOT / "outputs")
    cli.add_argument("--verify-only", action="store_true", help="Check previous runs")
    args = cli.parse_args()
    out = args.output.resolve()
    if args.experiment == "smoke":
        if args.verify_only:
            cli.error("Use main or gaps for reference validation")
        run_one("simulate.py", "conversation", "hit_hint21", out / "smoke", "--limit", 100)
        return
    if args.experiment == "main":
        fn, folder, name = strategy, out / "main", "strategy_comparison.csv"
    else:
        fn, folder, name = gaps, out, "prefix_gaps.csv"
    header, *refs = read_reference(name)
    rows = []
    for ref in refs:
        row = fn(folder, ref, not args.verify_only)
        validate_row(ref, row)
        rows.append(row)
    out.mkdir(exist_ok=True, parents=True)
    with (out / name).open("w", encoding="utf-8-sig", newline="") as file:
        csv.writer(file).writerows([header, *rows])
    print("Verified", out / name)


if __name__ == "__main__":
    main()
