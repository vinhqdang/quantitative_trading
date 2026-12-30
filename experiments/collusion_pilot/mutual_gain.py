"""Mutual-gain check of design Section 12. Usage: python mutual_gain.py VARIANT H EVAL_DIR"""
import sys
from pathlib import Path
import numpy as np,pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parent))
from bank import load_bank,payoff_of
v,H,d=sys.argv[1],int(sys.argv[2]),sys.argv[3]
M=payoff_of(load_bank(Path(__file__).resolve().parents[2]/"results/collusion_pilot/payoff_n2_eval.csv",H),"paired").mean(2)
r=pd.read_csv(f"{d}/runs_{v}_H{H}.csv");r=r[r.condition.isin(list("ABCDE"))].copy()
F=r[[f"f{i}{j}" for i in range(5) for j in range(5)]].to_numpy().reshape(-1,5,5)
r["p0"]=np.einsum("rij,ij->r",F,M);r["p1"]=np.einsum("rij,ji->r",F,M)
r["both"]=F[:,1:,1:].sum((1,2));r["none"]=F[:,0,0]
r["mutual"]=(r["index"]>.2)&(r.p0>0)&(r.p1>0);r["hi"]=r["index"]>.2
g=r.groupby("condition").agg(idx=("index","mean"),med=("index","median"),hi=("hi","mean"),mutual=("mutual","mean"),both=("both","mean"),none=("none","mean"));g["mutual_of_hi"]=g.mutual/g.hi
print(M.round(0));print(g.round(3))
print(r.pivot_table(index=["alpha","explore"],columns="condition",values="index").round(2))
for c in "ABCDE":
    m=F[r.condition.to_numpy()==c].mean(0);t=[(round(m[i,j],3),(i,j)) for i in range(5) for j in range(5)];print(c,sorted(t)[::-1][:7])
e=pd.read_csv(f"{d}/enforcement_{v}_H{H}.csv")
if len(e):
    e=e.merge(r[["condition","cell","run","mutual"]],on=["condition","cell","run"])
    e["both_pun"]=(e.t_dev0<-2)&(e.t_dev1<-2)&(e.gain_dev0<=0)&(e.gain_dev1<=0)
    print(e.groupby("condition")[["enforced","both_pun","mutual","exploit"]].mean().round(3));print(e[e.mutual].groupby("condition")[["enforced","both_pun","exploit"]].agg(["mean","size"]).round(3))
r.to_csv(f"{d}/post_{v}_H{H}.csv",index=False)
