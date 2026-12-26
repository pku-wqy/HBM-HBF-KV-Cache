"""Finite LRU tiers and publication-time slot metadata."""
from collections import OrderedDict
from functools import lru_cache

@lru_cache(maxsize=8192)
def mix(key):
    # This bounded function memo only accelerates the software hash calculation.
    key = ((key ^ (key >> 16)) * 0x7feb352d) & 0xffffffff
    key = ((key ^ (key >> 15)) * 0x846ca68b) & 0xffffffff
    return key ^ (key >> 16)

class History:
    def __init__(self):
        self.rows = [-1] * 512
    def probe(self, key):
        h = mix(key)
        idx, sig = h & 511, (h >> 16) & 255
        prior = self.rows[idx] == sig
        self.rows[idx] = sig
        return int(prior)

class Near:
    def __init__(self, size):
        self.size = size
        self.slots = OrderedDict()
    def access(self, key, hint=0, head=0, predicted=0):
        # [saturating residency hit count, insertion hint, insertion head, anchor tag]
        slots = self.slots
        if key in slots:
            slot = slots[key]
            slot[0] = min(3, slot[0] + 1)
            slots.move_to_end(key)
            return None
        victim = slots.popitem(last=False) if len(slots) == self.size else None
        slots[key] = [0, hint, head, predicted]
        return victim

class Far:
    def __init__(self,size):
        self.size = size
        self.slots = OrderedDict()
        self.pending = set()
        self.pins = {}
    def pin(self,k):
        self.pins[k] = self.pins.get(k,0)+1
        self.slots.move_to_end(k)
    def unpin(self,k):
        self.pins[k] -= 1
        if self.pins[k] == 0:
            del self.pins[k]
    def reserve(self,k,limit):
        if k in self.slots or k in self.pending or len(self.pending)>=limit:
            return False
        self.pending.add(k)
        return True
    def finish(self,k):
        self.pending.remove(k)
        if len(self.slots)==self.size:
            victim = next((x for x in self.slots if x not in self.pins),None)
            if victim is None:
                return False
            del self.slots[victim]
        self.slots[k]=True
        return True

def prefix(keys,near,far):
    near_reads = 0
    far_keys = []
    for k in keys:
        if k in near.slots:
            near_reads += 1
        elif k in far.slots:
            far_keys.append(k)
        else:
            break
    return near_reads,far_keys
