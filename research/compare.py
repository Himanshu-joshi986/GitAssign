"""Head-to-head comparison. Written before any competitor score was inspected.
Rules: epoch checkpoint per family = best macro validation MRR (one global choice per family). Fusion weights = cross-project
(selected on the other 13 projects' validation data). LambdaMART = trained on the other 13 projects' validation issues.
Every competitor is reported, whatever the outcome. GitAssign-R itself is unchanged."""
import io, contextlib, json, pickle
import numpy as np
with contextlib.redirect_stdout(io.StringIO()):
    from analyze import *
import lightgbm as lgb
N = {r: pickle.load(open(f"{HERE}/neural/{r.replace('/', '__')}.pkl", "rb")) for r in REPOS}
keys = sorted({k for r in REPOS for d in N[r].values() for k in d})
for r in REPOS:
    for o in DATA[r]:
        if o["elig"]: o["N"] = N[r][o["n"]]
nraw = lambda k: (lambda o: o["N"][k].astype(float))
VAL = {k: float(np.mean([(1 / ranks(nraw(k), r, "val")).mean() for r in REPOS])) for k in keys}
PICK = {f: max([k for k in keys if k.split("@")[0] == f], key=lambda k: VAL[k]) for f in ("bm25", "rnn", "gcn", "bert")}
LAB = dict(bm25="BM25 kNN", rnn="BiLSTM-attention", gcn="Graph (LightGCN)", bert="Fine-tuned DistilRoBERTa")
for f, k in PICK.items(): RK[LAB[f]] = {r: ranks(nraw(k), r) for r in REPOS}
# LambdaMART, leave-one-project-out, on exactly the GitAssign-R signals
def mat(r, sp):
    X, y, g = [], [], []
    for o in elig(r, sp):
        X.append(np.stack([o["F"][k] for k in REV], 1)); y.append(o["tmask"].astype(int)); g.append(len(o["cands"]))
    return np.vstack(X), np.concatenate(y), g
MV = {r: mat(r, "val") for r in REPOS}; lm = {}
for r in REPOS:
    tr = [x for x in REPOS if x != r]; m = lgb.LGBMRanker(n_estimators=200, learning_rate=.05, num_leaves=15, min_child_samples=20, random_state=0, verbose=-1, lambdarank_truncation_level=20)
    m.fit(np.vstack([MV[x][0] for x in tr]), np.concatenate([MV[x][1] for x in tr]), group=sum([MV[x][2] for x in tr], [])); lm[r] = m
RK["LambdaMART"] = {r: ranks((lambda m: lambda o: m.predict(np.stack([o["F"][k] for k in REV], 1)))(lm[r]), r) for r in REPOS}
# Fusion: GitAssign-R (cross-project weights) + alpha * per-issue softmax/normalised competitor score
def soft(k):
    def f(o):
        s = o["N"][k].astype(float); s = s - s.min(); return s / s.max() if k.split("@")[0] in ("gcn", "bm25") and s.max() > 0 else np.exp(o["N"][k] - o["N"][k].max())
    return f
AL = (0, .1, .2, .3, .5, .8, 1.2)
for f in ("bert", "gcn"):
    k = PICK[f]; s = soft(k); v = {}
    for r in REPOS:  # validation ranks of GitAssign-R use weights chosen without project r
        b = PER[R_](r); v[r] = [float((1 / ranks((lambda a: lambda o: b(o) + a * s(o))(a), r, "val")).mean()) for a in AL]
    ch = {r: AL[int(np.argmax(np.mean([v[x] for x in REPOS if x != r], 0)))] for r in REPOS}
    RK[f"GitAssign-R + {LAB[f]}"] = {r: ranks((lambda b, a: lambda o: b(o) + a * s(o))(PER[R_](r), ch[r]), r) for r in REPOS}
    print("alpha", f, sorted(set(ch.values())))
NEW = list(LAB.values()) + ["LambdaMART"] + [f"GitAssign-R + {LAB[f]}" for f in ("bert", "gcn")]
out = dict(val=VAL, pick=PICK, res={}, per={}, diff=[], diff_other=[])
for nm in NEW + [R_, "Most frequent (90 d)", "Revised + embedding, cross-project"]:
    out["res"][nm] = dict(all=macro(nm).tolist(), self=macro(nm, selfm).tolist(), other=macro(nm, oth).tolist()); out["per"][nm] = {r: float((1 / RK[nm][r]).mean()) for r in REPOS}
for nm in NEW:
    a, b = (nm, R_) if nm.startswith("GitAssign-R +") else (R_, nm); out["diff"].append(diff(a, b)); out["diff_other"].append(diff(a, b, mask=oth))
out["f90"] = [diff(nm, "Most frequent (90 d)") for nm in NEW]
json.dump(out, open(f"{HERE}/compare.json", "w"), indent=1, default=float)
print("picked", PICK, {k: round(v, 3) for k, v in VAL.items()})
for nm, v in sorted(out["res"].items(), key=lambda x: -x[1]["all"][3]): print(f"{nm:45s}", np.round(v["all"], 3), "self", round(v["self"][3], 3), "other", round(v["other"][3], 3))
for t in ("diff", "diff_other", "f90"):
    print("==", t)
    for d in out[t]: print(f"{d['a']} vs {d['b']}: {d['d']:+.3f} [{d['lo']:+.3f},{d['hi']:+.3f}] {d['win']}/{d['lose']} sig {d['sigwin']}/{d['siglose']} p={d['prepo']:.4f}")
