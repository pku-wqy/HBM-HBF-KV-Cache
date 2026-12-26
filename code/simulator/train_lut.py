"""Rebuild the 24 training-only classes used by the five native replay arms."""
import csv
import json
import sys

from run_native import DEFAULT_OUT, PROJECT, TRACES

sys.path.insert(0, str(PROJECT))
from src.admission import train, mask
from src.trace_loader import load


def main():
    data = PROJECT / "inputs"
    with (data / "configs/system.json").open() as stream:
        config = json.load(stream)
    config.update(config["profiles"][config["profile"]])
    with (data / "training/inputs.csv").open() as stream:
        splits = {row["trace"]: row for row in csv.DictReader(stream)}
    with (data / "training/lut.csv").open() as stream:
        expected = {(r["trace"], int(r["address"])): r for r in csv.DictReader(stream)
                    if r["scenario"] == "main" and r["policy"] == "elar"}
    rows = []
    for trace in TRACES:
        records, receipt = load(data / "data" / (trace + ".jsonl"), config["block_tokens"])
        split = splits[trace]
        if receipt["input_sha256"] != split["input_sha256"]:
            raise ValueError(f"Unexpected trace checksum: {trace}")
        cut = int(len(records) * config["train_fraction"])
        end = cut
        while end and records[end-1].arrival == records[cut].arrival:
            end -= 1
        if (end, cut) != (int(split["train_requests"]), int(split["test_first_index_zero_based"])):
            raise ValueError(f"Unexpected training split: {trace}")
        stats = train(records[:end], config["hbm_slots"], config["window_requests"])
        for entry in mask(stats, "elar", config):
            ref = expected[trace, entry["address"]]
            for field, value in entry.items():
                if value != type(value)(ref[field]):
                    raise ValueError(f"Training mismatch for {trace}, class {entry['address']}, {field}")
            rows.append(dict(trace=trace, scenario="main", policy="elar", **entry))
    dest = DEFAULT_OUT / "training/lut.csv"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.with_suffix(".tmp").open("w", newline="") as stream:
        w = csv.DictWriter(stream, rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    dest.with_suffix(".tmp").replace(dest)
    print(f"PASS: regenerated {len(rows)} frozen class records; outputs/training/lut.csv")


if __name__ == "__main__":
    main()
