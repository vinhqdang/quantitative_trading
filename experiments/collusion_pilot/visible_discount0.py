"""Added after the main run: condition E with discount 0 (visible actions, no future). Usage: python visible_discount0.py OUT.csv"""
import sys
from pathlib import Path
import numpy as np,pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parent))
import learn,evaluate as ev
from bank import *
H=700
if __name__=="__main__":
    tb=load_bank(learn.DEFAULT_TRAIN,H);pay=np.ascontiguousarray(payoff_of(tb,"paired"));sig=np.ascontiguousarray(signal_bins(signal_of(tb,"paired"),cuts(tb,"paired"))).astype(np.int64)
    M=payoff_of(load_bank(ev.DEFAULT_EVAL,H),"paired").mean(2);b=benchmarks(M);rows=[]
    for c,(al,f) in enumerate(learn.CELLS):
        for r in range(100):
            sd=int(np.random.SeedSequence([0,H,99,c,r]).generate_state(1)[0])
            pol=learn._train(pay,sig,learn.MODE_OTHER,2,25,0.0,al,-np.log(.001)/(f*2e6),2_000_000,pay.mean((1,2)),sd,1000)
            n,_=ev.simulate(pol,learn.MODE_OTHER,sig,sd+1);F=n/n.sum()
            rows.append((al,f,r,collusion_index(total_payoff(F,M),b.nash_total,b.joint_total),F[1:,1:].sum()))
    d=pd.DataFrame(rows,columns=["alpha","explore","run","index","both"]);d.to_csv(sys.argv[1],index=False)
    print("E0 index",d["index"].mean(),"share>0.2",(d["index"]>.2).mean(),"both",d.both.mean())
