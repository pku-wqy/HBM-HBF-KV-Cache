"""Load publisher-qualified prefix keys; never manufacture partial-block identities."""
from dataclasses import dataclass
import hashlib
import json

@dataclass(frozen=True)
class Request:
    arrival: float
    tokens: int
    output: int
    keys: tuple

def qualify(local_blocks):
    """Reference definition for datasets providing only block-local tokens."""
    parent = ()
    result = []
    for block in local_blocks:
        parent = (parent, block)
        result.append(parent)
    return result

def load(path, block_tokens):
    records = []
    parents = {}
    partial = 0
    for line in path.read_text(encoding="utf8").splitlines():
        obj = json.loads(line)
        n = obj["input_length"] // block_tokens
        keys = tuple(obj["hash_ids"][:n])
        assert len(keys) == n and obj["output_length"] >= 0
        assert n <= len(obj["hash_ids"]) <= (obj["input_length"] + block_tokens - 1)//block_tokens
        partial += len(obj["hash_ids"]) - n
        parent = None
        for key in keys:
            assert parents.setdefault(key, parent) == parent, "prefix hash reused under another parent"
            parent = key
        arrival = obj["timestamp"]/1000
        assert not records or records[-1].arrival <= arrival
        records.append(Request(arrival, obj["input_length"], obj["output_length"], keys))
    receipt = dict(requests=len(records), full_refs=sum(len(x.keys) for x in records),
                   partial_omitted=partial, distinct_keys=len(parents),
                   input_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    return records, receipt
