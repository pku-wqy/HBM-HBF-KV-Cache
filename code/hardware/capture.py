"""Observe the unmodified Hit/Hint21 bridge. Pack ordered stimulus + golden decisions."""
import sys, json
from pathlib import Path
h=Path(sys.argv[1]).resolve()
trace=sys.argv[2]
out=Path(sys.argv[3]).resolve()
sys.path.insert(0,str(h))
import simulate as sim
f=(out/(trace+'.vec')).open('w')
def emit(op,slot=0,v=0,p=0,side=0,root=False,a=False,b=False,d=False,expect=False,q=0):
    print('%d %d %d %d %d %d %d %d %d %d %d'%(op,slot,v,p,side,root,a,b,d,expect,q),file=f)
class Observed(sim.Dual):
    def attach(self,con):
        super().attach(con)
        self.map={}
        old=self.near.access
        def access(key,*args):
            p=self.prev
            self.prev=key
            v=old(key,*args)
            if key in self.map:
                assert self.parent[key]==p
                emit(3,self.map[key],q=len(self.pending))
            else:
                slot=self.map.pop(v[0]) if v else len(self.map)
                self.map[key]=slot
                if v:self.event=(slot,p or 0,p is None)
                else:emit(2,slot,p=p or 0,root=p is None,q=len(self.pending))
            return v
        self.near.access=access
    def publish(self,keys,now):
        self.advance(now)
        self.prev=None
        if keys:
            x=keys[min(1,len(keys)-1)]
            emit(1,side=x,a=x in self.near.slots,b=self.hbf.contains(str(x)),expect=self.present(x),q=len(self.pending))
        super().publish(keys,now)
    def _admit(self,key,slot,now):
        j,p,rt=self.event
        old=self.parent[key]
        a=old in self.near.slots
        b=self.hbf.contains(str(old))
        d=self.hbf.contains(str(key))
        n=len(self.pending)
        super()._admit(key,slot,now)
        emit(4,j,key,p,old or 0,rt,a,b,d,len(self.pending)>n,n)
    def _complete_write(self,key):
        emit(5,v=int(key),q=len(self.pending)+1)
        super()._complete_write(key)
sim.Dual=Observed
sys.argv=['simulate.py', trace,'hit_hint21',str(out),'--rate','0.5']
sim.main()
f.close()
met=json.loads((out/'full'/trace/'hit_hint21/metrics.json').read_text())
import csv
with (h/'results/strategy_comparison.csv').open(encoding='utf-8-sig') as fp:
    ref=next(row for row in csv.reader(fp) if row[:2]==[trace,'hit_hint21'])
assert int(ref[2])==met['completed']
assert int(ref[3])==met['write_blocks'] and int(ref[7])==met['read_blocks']
assert abs(float(ref[6])-met['ttft_p95_s']) < 1e-6
print('Replay OK',trace,met['completed'],met['evictions'],met['writes_issued'])
