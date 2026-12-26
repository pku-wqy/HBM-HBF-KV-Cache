"""Training-only labels and fixed-point probability -> preconfigured decision mask."""
from collections import defaultdict
from bisect import bisect_right
from .cache import History, Near

def address(slot):
    return (min(slot[0],2)<<2) | (slot[1]<<1) | slot[2]

def train(records, capacity, window):
    # The occurrence index spans training records only. Right-censor the suffix.
    occur = defaultdict(list)
    for i,r in enumerate(records):
        for k in r.keys:
            occur[k].append(i)
    near, history = Near(capacity), History()
    stats = [[0,0] for _ in range(12)]
    for i,r in enumerate(records):
        hint = history.probe(r.keys[0]) if r.keys else 0
        for pos,key in enumerate(r.keys):
            victim = near.access(key,hint,int(pos<8))
            if victim is None or i + window >= len(records):
                continue
            k,slot = victim
            j = bisect_right(occur[k],i)
            returns = int(j < len(occur[k]) and occur[k][j] <= i+window)
            group = stats[address(slot)]
            group[0] += 1
            group[1] += returns
    return stats

def block_bytes(c):
    return 2*c["layers"]*c["kv_heads"]*c["head_dim"]*c["dtype_bytes"]*c["block_tokens"]

def costs(c):
    b = block_bytes(c)
    tr = c["read_us"]*1e-6+b/(c["read_GB_s"]*1e9)
    tw = c["write_us"]*1e-6+b/(c["write_GB_s"]*1e9)
    tc = c["block_tokens"]/c["prefill_tok_s"]
    eh = b*8*c["hbm_pJ_bit"]*1e-12
    return dict(t_read=tr,t_write=tw,t_compute=tc,
                e_read=b*8*c["read_pJ_bit"]*1e-12+eh,
                e_write=b*8*c["write_pJ_bit"]*1e-12+eh,
                e_compute=c["gpu_prefill_w"]*tc)

def mask(stats, policy, c, *, operands=None):
    v = costs(c) if operands is None else operands
    rows = []
    # Pool strata with the removed feature, rather than feeding its constant value
    # to a table trained with that feature.
    def bucket(a):
        if policy=="no_hint": return a & ~2
        if policy=="no_count": return a & 3
        return a
    prior = (sum(s[1] for s in stats)+1)/(sum(s[0] for s in stats)+2)
    for a in range(12):
        groups = [s for i,s in enumerate(stats) if bucket(i)==bucket(a)]
        n = sum(s[0] for s in groups)
        pos = sum(s[1] for s in groups)
        p_q16 = round(65535*(pos+2*prior)/(n+2))
        p = p_q16/65535
        de = p*(v["e_compute"]-v["e_read"])-v["e_write"]
        dt = p*(v["t_compute"]-v["t_read"])-c["async_write_fraction"]*v["t_write"]
        score = de/v["e_compute"]+c["lambda_t"]*dt/v["t_compute"]
        if policy=="no_cost": decision = p>=0.5
        elif policy=="no_cost_prior": decision = p>=prior
        else: decision = score>0
        rows.append(dict(address=a,hitclass=a>>2,hint=(a>>1)&1,head=a&1,
                         samples=n,positives=pos,p_q16=p_q16,p=p,delta_j=de,
                         delta_s=dt,score=score,prior=prior,admit=int(decision),
                         admit_high=int(decision and p>=prior)))
    return rows

def qualifies(policy,slot,lut,pressure=False):
    if policy=="always": return True
    if policy=="resident": return slot[0]>0
    if policy=="history": return slot[0]>0 or slot[3]
    column = "admit_high" if policy=="elar_q" and pressure else "admit"
    return lut[address(slot)][column]
