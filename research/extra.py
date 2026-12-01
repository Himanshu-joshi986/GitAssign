"""Exploratory follow-ups (post hoc; labelled as such in the paper)."""
import io, contextlib, json, numpy as np
with contextlib.redirect_stdout(io.StringIO()):
    from analyze import *
X = {}
# 1. how (un)stable is a 10-issue evaluation?
g = np.random.default_rng(7); pa, pd_, sds, flips = [], [], [], {}
for r in REPOS:
    n = len(RK[S][r]); idx = np.array([g.choice(n, 10, replace=False) for _ in range(10000)])
    for nm in ("Ablation D", S): sds.append((nm, (1 / RK[nm][r])[idx].mean(1).std()))
    for a, b in ((S, "TF-IDF profile"), (R_, "Most frequent (90 d)"), ("Ablation D", "Ablation A"), ("Ablation E", "Ablation A")):
        d = (1 / RK[a][r] - 1 / RK[b][r]); full = d.mean(); flips.setdefault(f"{a} vs {b}", []).append(float((np.sign(d[idx].mean(1)) != np.sign(full)).mean()))
X["n10_sd"] = {nm: float(np.mean([v for k, v in sds if k == nm])) for nm in ("Ablation D", S)}
X["n10_flip"] = {k: float(np.mean(v)) for k, v in flips.items()}
# half-width of 95% interval for a paired MRR difference at n=10 (click)
r = "pallets/click"; d = 1 / RK["Ablation E"][r] - 1 / RK["Ablation A"][r]
X["click"] = {nm: met(RK[nm][r]) for nm in RK}; X["click_n"] = len(d)
# 2. frontier: extra workload penalty on the revised model
fr = []
for lam in (0, .02, .05, .1, .15, .2, .3, .4, .6):
    m, c, u = [], [], []
    for r in REPOS:
        base = PER[R_](r); cnt = {}; rr = []
        for o in elig(r, "test"):
            k, top = rank_of(o, base(o) - lam * o["F"]["W"]); rr.append(1 / k); dn = o["cands"][top]; cnt[dn] = cnt.get(dn, 0) + 1
        m.append(np.mean(rr)); c.append(100 * max(cnt.values()) / len(rr)); u.append(len(cnt))
    fr.append([lam, float(np.mean(m)), float(np.mean(c)), float(np.mean(u))])
X["frontier"] = fr
# 3. dormant candidates: restrict pool to accounts with a merged PR in the last 90 / 180 days (misses count as 0)
for days in (90, 180):
    hl = 2.0 ** (-days / 60)
    for nm, sc in (("Shipped", linear(SHIP)), ("TF-IDF profile", linear(dict(T=1))), ("Revised", None)):
        v, pool, keep = [], [], []
        for r in REPOS:
            f = sc or PER[R_](r); rr = []
            for o in elig(r, "test"):
                act = o["F"]["R"] >= hl; s = np.asarray(f(o), float).copy(); s[~act] = -1e9; k, _ = rank_of(o, s)
                rr.append(1 / k if (o["tmask"] & act).any() else 0); pool.append(act.sum()); keep.append((o["tmask"] & act).any())
            v.append(np.mean(rr))
        X[f"active{days}:{nm}"] = [float(np.mean(v)), float(np.median(pool)), float(np.mean(keep))]
X["median_pool"] = float(np.median([o["ncand"] for r in REPOS for o in elig(r, "test")]))
X["dormant_share"] = float(np.mean([(o["F"]["R"] < 2 ** (-365 / 60)).mean() for r in REPOS for o in elig(r, "test")]))
# 4. reporter-first rule on top of the revised model
RK["revrep"] = {r: ranks((lambda f: lambda o: f(o) + 10 * o["F"]["rep"])(PER[R_](r)), r) for r in REPOS}
X["revrep"] = [list(map(float, macro("revrep"))), list(map(float, macro("revrep", selfm))), list(map(float, macro("revrep", oth)))]
# 4b. workload / recency dependence
act, al = [], []
for r in REPOS:
    for o in elig(r, "test"):
        act.append(o["F"]["W"][o["tmask"]].max() > 0); al.append((o["F"]["W"] > 0).mean())
X["W_true_nonzero"] = float(np.mean(act)); X["W_cand_nonzero"] = float(np.mean(al))
# 5. unconditional (cold-start counted as failure)
X["uncond"] = {nm: float(np.mean([(1 / RK[nm][r]).sum() / tab[r]["test"] for r in REPOS])) for nm in (S, R_, "Most frequent (90 d)", "Revised + embedding, cross-project")}
X["macro_cov"] = float(np.mean([tab[r]["cov"] for r in REPOS])); X["macro_self"] = float(np.mean([tab[r]["selff"] for r in REPOS]))
X["fnz"] = [float(np.mean([tab[r][k] for r in REPOS])) for k in ("ment", "fnz", "fixnz", "c0", "cf")]
# 6. pooled (micro) MRR
X["micro"] = {nm: float(np.mean(np.concatenate([1 / RK[nm][r] for r in REPOS]))) for nm in RK}
# 7. leave-click-out
X["noclick"] = {nm: float(np.mean([met(RK[nm][r])[3] for r in REPOS if r != "pallets/click"])) for nm in (S, R_, "Most frequent (90 d)", "TF-IDF profile")}
X["times"] = [int(min(o["t"] for r in REPOS for o in elig(r, "test"))), int(max(o["t"] for r in REPOS for o in elig(r, "test")))]
json.dump(X, open(f"{HERE}/extra.json", "w"), indent=1); print(json.dumps(X, indent=0)[:9000])
