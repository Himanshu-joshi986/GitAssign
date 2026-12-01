"""Protocol (fixed before looking at multi-repo results):
 - per repo, linked issues ordered by creation: 60% warm-up / 20% validation / 20% test. Weights only ever tuned on validation.
 - primary metric: MRR on eligible test issues, macro-averaged over repos. Expected tie handling = production (round 4, name order).
 - paired stats: per-repo Wilcoxon + Holm; pooled macro difference with stratified bootstrap CI (10k).
"""
import pickle, glob, os, json, sys
import numpy as np
from scipy.stats import wilcoxon
HERE = os.path.dirname(os.path.abspath(__file__))
rng = np.random.default_rng(20261201)
DATA, STATS = {}, {}
for f in sorted(glob.glob(f"{HERE}/out/*.pkl")):
    r = os.path.basename(f)[:-4].replace("__", "/"); DATA[r], STATS[r] = pickle.load(open(f, "rb"))
REPOS = list(DATA)
SIG = dict(T="T", P="P", C="C0", F="F", R="R", W="W")  # leak-free components


def wt(T=0, P=0, C=0, F=0, R=0, W=0, **k): return dict(T=T, P=P, C0=C, F=F, R=R, W=-W, **k)


CONF = {"A": wt(1), "B": wt(.6, 0, .4), "C": wt(.45, 0, .3, .25), "D": wt(.4, 0, .25, .25, .1), "E": wt(.35, .25, .15, .15, .05)}
SHIP = wt(.30, .20, .15, .10, .05, .05)


def elig(r, sp): return [o for o in DATA[r] if o["elig"] and o["split"] == sp]


def prep():
    for r in REPOS:
        for o in DATA[r]:
            if not o["elig"]: continue
            F = o["F"]; mx = lambda a: a / a.max() if a.max() > 0 else a
            F["A90"] = mx(np.log1p(F["f90"])); F["Aall"] = mx(np.log1p(F["freq"]))
            F["kn"] = mx(F["knn"]); F["em"] = mx(F["emb"])
            o["tmask"] = np.isin(o["cands"], o["truth"]); o["cf"] = np.argsort(np.argsort([c.casefold() for c in o["cands"]], kind="stable"))


prep()


def rank_of(o, s):
    s = np.round(s, 4) if s.dtype != bool else s
    order = np.lexsort((o["cf"], -s)); return int(np.argmax(o["tmask"][order])) + 1, order[0]


def linear(w): return lambda o: sum(v * o["F"][k] for k, v in w.items() if v)


def ranks(sc, r, sp="test"): return np.array([rank_of(o, np.asarray(sc(o), float))[0] for o in elig(r, sp)])


def met(rk): return [np.mean(rk <= k) * 100 for k in (1, 3, 5)] + [np.mean(1 / rk)]


raw = lambda k: (lambda o: o["F"][k].astype(float))
METH = {f"Ablation {k}": linear(w) for k, w in CONF.items()}
METH["Shipped (6 signals)"] = linear(SHIP)
BASE = {"Random": None, "Most frequent (all)": raw("freq"), "Most frequent (90 d)": raw("f90"), "Last active": lambda o: o["F"]["rec"] / 1e4,
        "Reporter, then freq. 90 d": lambda o: o["F"]["rep"] * 1e4 + o["F"]["f90"],
        "TF-IDF profile": linear(dict(T=1)), "TF-IDF kNN": raw("knn"), "Embedding kNN": raw("emb"), "Naive Bayes": raw("nb"), "Linear SVM": raw("svm")}

# ---- weight tuning on validation only (random Dirichlet search) ----
ORIG = ["T", "P", "C0", "F", "R", "W"]
REV = ["T", "kn", "C0", "Ffix", "R", "W", "A90", "Aall"]
REVE = REV + ["em"]


def tensor(r, sp, feats):
    return [(np.stack([(-1 if k == "W" else 1) * o["F"][k] for k in feats], 1).astype(np.float32), o["tmask"], o["cf"]) for o in elig(r, sp)]


def search(feats, n=600):
    W = np.vstack([rng.dirichlet(np.ones(len(feats)) * a, n // 2) for a in (1.0, .5)]).astype(np.float32)
    val = {}
    for r in REPOS:
        acc = np.zeros(len(W)); T = tensor(r, "val", feats)
        for X, m, cf in T:
            S = np.round(X @ W.T, 4) - cf[:, None] * 1e-8
            best = S[m].max(0); acc += 1 / (1 + (S > best).sum(0))
        val[r] = acc / max(len(T), 1)
    own = {r: W[val[r].argmax()] for r in REPOS}
    loro = {r: W[np.mean([val[x] for x in REPOS if x != r], 0).argmax()] for r in REPOS}
    glob_ = W[np.mean([val[x] for x in REPOS], 0).argmax()]
    return own, loro, glob_


def lw(feats, w): return linear({k: float(-v if k == "W" else v) for k, v in zip(feats, w)})


TUNED = {}
for nm, feats in (("orig", ORIG), ("rev", REV), ("reve", REVE)):
    own, loro, g = search(feats); TUNED[nm] = dict(feats=feats, own=own, loro=loro, glob=g)
PER = {"Original signals, tuned per project": lambda r: lw(ORIG, TUNED["orig"]["own"][r]),
       "Original signals, cross-project": lambda r: lw(ORIG, TUNED["orig"]["loro"][r]),
       "Revised signals, tuned per project": lambda r: lw(REV, TUNED["rev"]["own"][r]),
       "Revised signals, cross-project": lambda r: lw(REV, TUNED["rev"]["loro"][r]),
       "Revised + embedding, cross-project": lambda r: lw(REVE, TUNED["reve"]["loro"][r])}
RK = {}
for nm, sc in {**BASE, **METH}.items():
    if sc: RK[nm] = {r: ranks(sc, r) for r in REPOS}
for nm, mk in PER.items(): RK[nm] = {r: ranks(mk(r), r) for r in REPOS}
# leave-one-out of shipped, and implementation variants
NAMES = dict(T="text", P="past-issue", C0="component", F="file", R="recency", W="workload")
for k in SHIP: RK[f"Shipped - {NAMES[k]}"] = {r: ranks(linear({a: b for a, b in SHIP.items() if a != k}), r) for r in REPOS}
rep = lambda old, new: linear({(new if a == old else a): b for a, b in SHIP.items()})
for nm, sc in (("Shipped, leaky labels", rep("C0", "C")), ("Shipped, corpus-IDF past", rep("P", "Pc")), ("Shipped, max past", rep("P", "Pmax")), ("Shipped, repaired file match", rep("F", "Ffix"))):
    RK[nm] = {r: ranks(sc, r) for r in REPOS}


def random_expect(r):
    v = []
    for o in elig(r, "test"):
        n, g = o["ncand"], int(o["tmask"].sum()); p = []; surv = 1.0
        for i in range(1, n - g + 2):
            h = surv * g / (n - i + 1); p.append(h); surv -= h
        p = np.array(p); v.append([p[:1].sum() * 100, p[:3].sum() * 100, p[:5].sum() * 100, (p / np.arange(1, len(p) + 1)).sum()])
    return np.mean(v, 0)


def macro(nm, mask=None):
    return np.mean([met(RK[nm][r] if mask is None else RK[nm][r][mask[r]]) for r in REPOS if mask is None or mask[r].any()], 0)


RES = {nm: macro(nm) for nm in RK}; RES["Random"] = np.mean([random_expect(r) for r in REPOS], 0)
selfm = {r: np.array([o["rep"] in o["truth"] for o in elig(r, "test")]) for r in REPOS}
oth = {r: ~selfm[r] for r in REPOS}


def diff(a, b, mask=None, B=10000):
    boots = np.zeros(B); per = []; ps = []; w = l = 0
    for r in REPOS:
        d = 1 / RK[a][r] - 1 / RK[b][r]
        if mask is not None: d = d[mask[r]]
        if not len(d): continue
        per.append(d.mean()); boots += d[rng.integers(0, len(d), (B, len(d)))].mean(1)
        ps.append(wilcoxon(d).pvalue if (d != 0).any() else 1.0)
    boots /= len(per); o = np.argsort(ps); m = len(ps); adj = np.zeros(m); run = 0
    for i, j in enumerate(o):
        run = max(run, (m - i) * ps[j]); adj[j] = min(run, 1)
    per = np.array(per)
    try: prepo = float(wilcoxon(per).pvalue)
    except ValueError: prepo = 1.0
    return dict(a=a, b=b, d=float(per.mean()), lo=float(np.quantile(boots, .025)), hi=float(np.quantile(boots, .975)),
                win=int((per > 0).sum()), lose=int((per < 0).sum()), sigwin=int(((adj < .05) & (per > 0)).sum()),
                siglose=int(((adj < .05) & (per < 0)).sum()), prepo=prepo)


def conc(sc_of):
    out = []
    for r in REPOS:
        sc = sc_of(r); c = {}
        for o in elig(r, "test"):
            d = o["cands"][rank_of(o, np.asarray(sc(o), float))[1]]; c[d] = c.get(d, 0) + 1
        v = np.array(list(c.values())); out.append([v.max() / v.sum() * 100, len(v)])
    return np.mean(out, 0)


S = "Shipped (6 signals)"; R_ = "Revised signals, cross-project"
PAIRS = [(S, "TF-IDF profile"), (S, "Most frequent (90 d)"), (S, "Most frequent (all)"), (S, "Last active"), (S, "Linear SVM"), (S, "TF-IDF kNN"), (S, "Embedding kNN"),
         (R_, S), (R_, "Most frequent (90 d)"), (R_, "Linear SVM"), (R_, "Embedding kNN"), (R_, "Original signals, cross-project"), ("Original signals, cross-project", S),
         ("Original signals, cross-project", "Most frequent (90 d)"), ("Revised signals, tuned per project", R_), ("Revised + embedding, cross-project", R_)]
PAIRS += [("Ablation " + b, "Ablation " + a) for a, b in zip("ABCD", "BCDE")]
PAIRS += [(S, f"Shipped - {v}") for v in NAMES.values()] + [(x, S) for x in RK if x.startswith("Shipped,")]
DIFF = [diff(*p) for p in PAIRS]
STRAT = {nm: dict(self=macro(nm, selfm).tolist(), other=macro(nm, oth).tolist()) for nm in RK}
DIFFO = [diff(*p, mask=oth) for p in PAIRS[:16]]
tab = {}
for r in REPOS:
    te = [o for o in DATA[r] if o["split"] == "test"]; e = elig(r, "test"); va = elig(r, "val"); top = {}
    for o in e:
        for d in o["truth"]: top[d] = top.get(d, 0) + 1
    tab[r] = dict(STATS[r], test=len(te), elig=len(e), val=len(va), cov=100 * len(e) / len(te), cands=float(np.median([o["ncand"] for o in e])),
                  selff=100 * selfm[r].mean(), topshare=100 * max(top.values()) / len(e), ment=100 * np.mean([o["ment"] > 0 for o in e]),
                  fnz=100 * np.mean([o["F"]["F"].max() > 0 for o in e]), fixnz=100 * np.mean([o["F"]["Ffix"].max() > 0 for o in e]), c0=100 * np.mean([o["nc0"] > 0 for o in e]), cf=100 * np.mean([o["ncf"] > 0 for o in e]),
                  uncov_new=len(te) - len(e))
CONC = {"Most frequent (90 d)": conc(lambda r: BASE["Most frequent (90 d)"]), S: conc(lambda r: linear(SHIP)), "TF-IDF profile": conc(lambda r: linear(dict(T=1))), R_: conc(PER[R_]), "Linear SVM": conc(lambda r: BASE["Linear SVM"])}
act = {r: 100 * max(c.values()) / sum(c.values()) for r in REPOS for c in [{d: sum(d in o["truth"] for o in elig(r, "test")) for d in {x for o in elig(r, "test") for x in o["truth"]}}]}
J = dict(table=tab, res={k: list(map(float, v)) for k, v in RES.items()}, per={nm: {r: met(RK[nm][r]) for r in REPOS} for nm in RK}, diff=DIFF, diff_other=DIFFO, strat=STRAT,
         conc={k: list(map(float, v)) for k, v in CONC.items()}, acttop=float(np.mean(list(act.values()))),
         weights={k: dict(feats=v["feats"], glob=v["glob"].tolist(), loro_mean=np.mean(list(v["loro"].values()), 0).tolist(), n_distinct=len({tuple(x) for x in v["loro"].values()})) for k, v in TUNED.items()})
json.dump(J, open(f"{HERE}/results.json", "w"), indent=1, default=float)
pr = lambda *a: print(*a)
for r, v in tab.items(): pr(r, {k: round(x, 1) if isinstance(x, float) else x for k, x in v.items()})
pr("TOTAL", {k: sum(v[k] for v in tab.values()) for k in ("issues", "prs", "linked", "test", "elig")})
pr("\n== macro"); [pr(f"{k:40s}", np.round(v, 3), "| self", np.round(STRAT[k]["self"], 3)[[0, 3]] if k in STRAT else "", "other", np.round(STRAT[k]["other"], 3)[[0, 3]] if k in STRAT else "") for k, v in sorted(RES.items(), key=lambda x: -x[1][3])]
for nm, D in (("ALL", DIFF), ("NON-SELF", DIFFO)):
    pr("\n==", nm); [pr({k: round(v, 4) if isinstance(v, float) else v for k, v in d.items()}) for d in D]
pr(J["conc"], J["acttop"]); pr(json.dumps(J["weights"], indent=0))
pr("\n== MRR per repo"); cols = ["Most frequent (90 d)", "TF-IDF profile", "Linear SVM", S, "Original signals, cross-project", R_]; pr(cols)
for r in REPOS: pr(r, [round(float(met(RK[c][r])[3]), 3) for c in cols])
