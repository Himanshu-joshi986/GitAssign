"""Robustness checks added AFTER seeing compare.py (post hoc), designed to favour the competitors."""
import io,contextlib,json,pickle,numpy as np
import neural; from replay import build
with contextlib.redirect_stdout(io.StringIO()):
    from compare import *
# (1) more checkpoints below the boundary for the graph model, again chosen on validation only
neural.CK["gcn"]=(5,10,20,30,50); G={k:{"val":{},"test":{}} for k in neural.CK["gcn"]}; fresh={}
for r in REPOS:
    L=build(r)[2]; E=np.load(f"{HERE}/out/{r.replace('/','__')}.emb.npy"); pos={x["n"]:k for k,x in enumerate(L)}; fr=[]
    for sp in("val","test"):
        O=elig(r,sp); acc={k:[] for k in G}
        for ch in np.array_split(np.arange(len(O)),3):
            c=[O[i] for i in ch]
            if not c: continue
            tr=[k for k in range(len(L)) if L[k]["known"]<c[0]["t"]]; names,sc=neural.fit_gcn(L,tr,[pos[o["n"]] for o in c],E)
            for ep,M in sc.items():
                for a,o in enumerate(c):
                    v=dict(zip(names,M[a])); lo=float(M[a].min())-1
                    acc[ep].append(rank_of(o,np.array([v.get(d,lo) for d in o["cands"]],float))[0])
            if sp=="test": m=np.zeros(len(c),bool); m[:max(1,len(c)//3)]=True; fr.append(m)
        for ep in G: G[ep][sp][r]=np.array(acc[ep])
    fresh[r]=np.concatenate(fr)
gv={k:float(np.mean([(1/G[k]["val"][r]).mean() for r in REPOS])) for k in G}; best=max(gv,key=gv.get); RK["Graph, extended"]=G[best]["test"]
X=dict(gcn_val=gv,gcn_pick=best,gcn_test=list(map(float,macro("Graph, extended"))),gcn_diff=diff(R_,"Graph, extended"))
# (2) freshest third after each retraining
X["fresh"]={n:diff(R_,n,mask=fresh) for n in LAB.values()}
X["fresh_mrr"]={n:float(macro(n,fresh)[3]) for n in list(LAB.values())+[R_,"Most frequent (90 d)"]}
# (3) who wins at the top, best-of-family summary
E_="Revised + embedding, cross-project"
X["emb_lm"]=diff(E_,"LambdaMART"); X["emb_lm_other"]=diff(E_,"LambdaMART",mask=oth)
X["emb"]={n:diff(E_,n) for n in LAB.values()}
X["conc"]={"LambdaMART":list(map(float,conc(lambda r:(lambda o:lm[r].predict(np.stack([o["F"][k] for k in REV],1)))))),"bert":list(map(float,conc(lambda r:nraw(PICK["bert"]))))}
X["lm_lost"]=[r for r in REPOS if (1/RK["LambdaMART"][r]).mean()<(1/RK[R_][r]).mean()]
json.dump(X,open(f"{HERE}/robust.json","w"),indent=1,default=float); print(json.dumps(X,default=float))
