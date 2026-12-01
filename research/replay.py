"""Leak-free chronological replay. For each val/test issue: features for every candidate, using only
information observable at issue.createdAt. Vectorised re-implementation of backend/app/core (see parity.py)."""
import gzip, json, os, sys, math, pickle, bisect, time
from datetime import datetime
from collections import defaultdict
import numpy as np, scipy.sparse as sp
from sklearn.feature_extraction.text import CountVectorizer, TfidfTransformer
from sklearn.svm import LinearSVC
from sklearn.naive_bayes import MultinomialNB

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "studied_version", "backend"))
from app.core.issue_extractor import FILE_PATTERN, SEVERITY_KEYWORDS, LOW_PRIORITY_KEYWORDS

DAY = 86400.0
LABEL_GRACE = 300  # labels added within 5 minutes of opening count as "at creation"
NON = set(SEVERITY_KEYWORDS) | set(LOW_PRIORITY_KEYWORDS)
FEATS = "T P Pc Pmax C C0 F Ffix R W freq f90 knn emb rep svm nb rec".split()


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def load(repo):
    f = os.path.join(HERE, "data", repo.replace("/", "__"))
    rd = lambda k: [json.loads(l) for l in gzip.open(f"{f}.{k}.jsonl.gz", "rt", encoding="utf8")]
    return rd("issues"), rd("prs")


def isbot(a):
    return a is None or a["__typename"] != "User" or a["login"].lower().endswith(("[bot]", "-bot", "bot"))


def comp(labels):
    return [x for x in dict.fromkeys(labels) if x not in NON]


def build(repo):
    issues, prs = load(repo)
    I = {}
    for r in issues:
        t0 = ts(r["createdAt"]); init = set(); asg = []; op = {}
        final = [l["name"].lower() for l in r["labels"]["nodes"]]
        for e in r["timelineItems"]["nodes"]:
            k = e["__typename"]; et = ts(e["createdAt"])
            if k == "LabeledEvent" and et <= t0 + LABEL_GRACE: init.add(e["label"]["name"].lower())
            elif k == "UnlabeledEvent" and et <= t0 + LABEL_GRACE: init.discard(e["label"]["name"].lower())
            elif k in ("AssignedEvent", "UnassignedEvent"):
                l = (e.get("assignee") or {}).get("login")
                if not l: continue
                if k == "AssignedEvent": op.setdefault(l, et)
                elif l in op: asg.append((l, op.pop(l), et))
        end = ts(r["closedAt"]) if r["closedAt"] else 9e12
        asg = [(l, a, min(b, end)) for l, a, b in asg] + [(l, a, end) for l, a in op.items()]
        I[r["number"]] = dict(n=r["number"], t=t0, close=end, closed=r["state"] == "CLOSED",
                              np=r["stateReason"] == "NOT_PLANNED", text=f"{r['title']} {r['body'] or ''}",
                              body=(r["body"] or "").lower(), cf=comp(final), c0=comp(sorted(init)),
                              rep=(r["author"] or {}).get("login"), asg=asg)
    stats = dict(issues=len(issues), prs=len(prs)); P = []; links = defaultdict(list); botl = 0
    for p in prs:
        refs = [x["number"] for x in p["closingIssuesReferences"]["nodes"]
                if x["repository"]["nameWithOwner"].lower() == repo.lower()]
        if isbot(p["author"]):
            botl += len(refs); continue
        d = p["author"]["login"]
        P.append((ts(p["mergedAt"]), d, [x["path"] for x in p["files"]["nodes"]]))
        for n in refs:
            if n in I: links[n].append((d, ts(p["createdAt"]), ts(p["mergedAt"])))
    P.sort(); L = []; pre = 0
    for n, ls in links.items():
        i = I[n]
        if not i["closed"] or i["np"]: continue
        # a PR opened before its issue means the resolver was already decided: not a triage decision
        truth = {d for d, c, _ in ls if c > i["t"]}
        pre += not truth
        L.append(dict(i, known=max([i["close"]] + [m for _, _, m in ls]),
                      devs=list(dict.fromkeys(d for d, _, _ in ls)), truth=truth))
    L.sort(key=lambda x: x["t"])
    stats.update(linked=len(L), fixfirst=pre, botlinks=botl, devs=len({d for x in L for d in x["devs"]}))
    return I, P, L, stats


def idf_norm(M, idf):
    X = M.multiply(idf).tocsr()
    n = np.sqrt(np.asarray(X.multiply(X).sum(1)).ravel()); n[n == 0] = 1
    return sp.diags(1 / n).dot(X).tocsr()


def dense(a):
    return np.asarray(a.toarray()).ravel()


def run(repo, emb=None):
    I, P, L, stats = build(repo); n = len(L); tr, va = int(.6 * n), int(.8 * n)
    cv = CountVectorizer(stop_words="english"); X = cv.fit_transform([x["text"] for x in L]).tocsr()
    order = sorted(range(n), key=lambda k: L[k]["known"]); ptr = pp = 0
    hist = defaultdict(list); known = []; docs = {}; last = {}; merges = set()
    files = defaultdict(lambda: defaultdict(int)); low = defaultdict(lambda: defaultdict(int)); tot = defaultdict(int)
    compF = defaultdict(set); dres = defaultdict(list)
    asg = [(d, a, b) for i in I.values() for d, a, b in i["asg"]]
    out = []; model = None; tick = 0; t_ = time.time()
    for q in range(tr, n):
        x = L[q]; t = x["t"]
        dirty = set()
        while ptr < n and L[order[ptr]]["known"] < t:
            k = order[ptr]; ptr += 1; known.append(k)
            for d in L[k]["devs"]:
                hist[d].insert(0, k); dres[d].append(L[k]["known"]); compF[d] |= set(L[k]["cf"]); dirty.add(d)
        for d in dirty:
            docs[d] = cv.transform([" ".join(L[j]["text"] for j in hist[d])[:50000]])
        while pp < len(P) and P[pp][0] < t:
            m, d, fs = P[pp]; pp += 1; last[d] = m; merges.add(d)
            for f in fs:
                files[d][f] += 1; tot[d] += 1; low[d][f.lower()] += 1
        if not x["truth"]: continue
        C = sorted(merges); ci = {d: j for j, d in enumerate(C)}; D = len(C)
        base = dict(n=x["n"], split="val" if q < va else "test", t=t, truth=sorted(x["truth"]), rep=x["rep"], ncand=D)
        base["elig"] = any(d in ci for d in x["truth"])
        if not base["elig"]:
            out.append(base); continue
        F = {k: np.zeros(D) for k in FEATS}
        dd = [d for d in C if d in docs]
        if dd:
            M = sp.vstack([docs[d] for d in dd]).tocsr(); s = np.asarray(M.sum(0)).ravel()
            pres = np.flatnonzero(s > 0); top = np.sort(pres[(-s[pres]).argsort()[:5000]])  # same tie order as scikit-learn
            M = M[:, top]; df = np.bincount(M.indices, minlength=len(top)); idf = np.log((1 + len(dd)) / (1 + df)) + 1
            qv = idf_norm(X[[q]][:, top], idf)
            F["T"][[ci[d] for d in dd]] = dense(idf_norm(M, idf) @ qv.T)
            sim = dense(idf_norm(X[known][:, top], idf) @ qv.T); sm = dict(zip(known, sim))
            # Production P: a fresh two-document TF-IDF per pair (shared idf = 1, unshared idf = ln(3/2)+1)
            K2 = (math.log(1.5) + 1) ** 2; qr = X[[q]]; HX = X[known]; q2 = qr.multiply(qr); HB = HX.copy(); HB.data[:] = 1
            qb = qr.copy(); qb.data[:] = 1; dot = dense(HX @ qr.T)
            nq = K2 * q2.sum() - (K2 - 1) * dense(HB @ q2.T)
            nh = K2 * np.asarray(HX.multiply(HX).sum(1)).ravel() - (K2 - 1) * dense(HX.multiply(HX).tocsr() @ qb.T)
            pr = dict(zip(known, dot / np.sqrt(np.maximum(nq * nh, 1e-9))))
            for d in dd:
                F["P"][ci[d]] = np.mean([pr[k] for k in hist[d][:50]])
                v = [sm[k] for k in hist[d][:50] if L[k]["text"].strip()]
                if v:
                    F["Pc"][ci[d]] = np.mean(v); F["Pmax"][ci[d]] = max(sm[k] for k in hist[d])
            for j in np.argsort(-sim, kind="stable")[:20]:
                for d in L[known[j]]["devs"]:
                    if d in ci: F["knn"][ci[d]] += sim[j]
            if emb is not None:
                e = emb[known] @ emb[q]
                for j in np.argsort(-e, kind="stable")[:20]:
                    for d in L[known[j]]["devs"]:
                        if d in ci: F["emb"][ci[d]] += max(e[j], 0)
        ment = set(FILE_PATTERN.findall(x["body"])); bn = {m.split("/")[-1] for m in ment}
        for d, j in ci.items():
            if x["cf"]: F["C"][j] = sum(c in compF[d] for c in x["cf"]) / len(x["cf"])
            if x["c0"]: F["C0"][j] = sum(c in compF[d] for c in x["c0"]) / len(x["c0"])
            if ment and tot[d]:
                F["F"][j] = min(sum(files[d].get(f, 0) for f in ment) / tot[d], 1)
                F["Ffix"][j] = math.log1p(sum(v for f, v in low[d].items() if f.rsplit("/", 1)[-1] in bn))
            F["R"][j] = math.exp(-math.log(2) * int((t - last[d]) // DAY) / 60); F["rec"][j] = last[d]
            F["freq"][j] = len(dres[d]); F["f90"][j] = len(dres[d]) - bisect.bisect_left(dres[d], t - 90 * DAY)
            F["rep"][j] = d == x["rep"]
        if F["Ffix"].max() > 0: F["Ffix"] /= F["Ffix"].max()
        for d, a, b in asg:
            if a < t < b and d in ci: F["W"][ci[d]] += 1
        F["W"] = np.minimum(F["W"] / 3, 1)
        if tick % 50 == 0 and len(known) > 20:
            Y = [L[k]["devs"][0] for k in known]; tf = TfidfTransformer(sublinear_tf=True); Z = tf.fit_transform(X[known])
            if len(set(Y)) > 2: model = (tf, LinearSVC(C=1.0).fit(Z, Y), MultinomialNB(alpha=.1).fit(X[known], Y))
        tick += 1
        F["svm"][:] = -1e6; F["nb"][:] = -1e6
        if model:
            tf, sv, nb = model
            for c, u, w in zip(sv.classes_, np.ravel(sv.decision_function(tf.transform(X[[q]]))),
                               nb.predict_log_proba(X[[q]])[0]):
                if c in ci:
                    F["svm"][ci[c]] = u; F["nb"][ci[c]] = w
        base.update(cands=C, F={k: v.astype(np.float32 if k != "rec" else float) for k, v in F.items()},
                    ment=len(ment), nc0=len(x["c0"]), ncf=len(x["cf"]), nknown=len(known), labdiff=x["c0"] != sorted(x["cf"]))
        out.append(base)
    stats["sec"] = round(time.time() - t_, 1)
    return out, stats, (L, X, cv)


if __name__ == "__main__":
    os.makedirs(f"{HERE}/out", exist_ok=True)
    for repo in sys.argv[1:]:
        s = repo.replace("/", "__"); ef = f"{HERE}/out/{s}.emb.npy"
        out, stats, _ = run(repo, np.load(ef) if os.path.exists(ef) else None)
        pickle.dump((out, stats), open(f"{HERE}/out/{s}.pkl", "wb"))
        print(repo, stats, "queries", len(out), "eligible", sum(o["elig"] for o in out), flush=True)
