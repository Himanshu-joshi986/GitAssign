"""Does GitAssign-R in the application reproduce the research GitAssign-R, with the same (global) weights?
Independent of studied_version: loads the current backend. Compares reciprocal ranks on sampled eligible test issues."""
import os, sys, json, pickle, gzip, datetime as dt, subprocess
import numpy as np
H = os.path.dirname(os.path.abspath(__file__))
if len(sys.argv) > 1 and sys.argv[1] != "--rank":       # stage 1: build inputs with the studied version
    import replay
    iso = lambda s: dt.datetime.fromtimestamp(s, dt.timezone.utc).isoformat()
    for repo in sys.argv[1:]:
        I, P, L, _ = replay.build(repo); idx = {x["n"]: x for x in L}; jobs = []
        raw = {r["number"]: r for r in replay.load(repo)[0]}
        out, _ = pickle.load(open(f"{H}/out/{repo.replace('/', '__')}.pkl", "rb"))
        for o in [o for o in out if o["elig"] and o["split"] == "test"][::10]:
            h, fl, last = {}, {}, {}
            for x in sorted([x for x in L if x["known"] < o["t"]], key=lambda x: x["known"], reverse=True):
                for d in x["devs"]: h.setdefault(d, []).append(x)
            for m, d, fs in P:
                if m < o["t"]:
                    last[d] = m; f = fl.setdefault(d, {})
                    for p in fs: f[p] = f.get(p, 0) + 1
            prof = []
            for j, d in enumerate(o["cands"]):
                xs = h.get(d, []); comp = {c: 1 for x in xs for c in x["cf"]}
                prof.append(dict(username=d, resolved_text=" ".join(x["text"] for x in xs)[:50000],
                    resolved_issues_json=json.dumps([x["text"] for x in xs][:1000]),
                    evidence_json=json.dumps([{"issue_num": x["n"], "closed_at": iso(x["known"])} for x in xs][:1000]),
                    files_json=json.dumps(fl.get(d, {})), components_json=json.dumps(comp), last_active=iso(last[d]),
                    open_issue_count=int(round(float(o["F"]["W"][j]) * 3)), resolved_count=len(xs)))
            x = idx[o["n"]]; F = o["F"]; mx = lambda a: a / a.max() if a.max() > 0 else a
            s = (.0180 * F["T"] + .1042 * mx(F["knn"]) + .0496 * F["C0"] + .2457 * F["Ffix"] + .3196 * F["R"] - .0061 * F["W"]
                 + .1483 * mx(np.log1p(F["f90"])) + .1085 * mx(np.log1p(F["freq"])))
            q = sorted(range(len(s)), key=lambda j: (-round(float(s[j]), 4), o["cands"][j].casefold()))
            rr = 1 / (1 + min(k for k, j in enumerate(q) if o["cands"][j] in o["truth"]))
            jobs.append((dict(repo="r", number=x["n"], title=raw[x["n"]]["title"], body=raw[x["n"]]["body"], labels=json.dumps(x["c0"])), iso(o["t"]), prof, o["truth"], rr))
        f = f"{H}/parity_app.tmp"; pickle.dump(jobs, open(f, "wb"))
        print(repo, subprocess.run([sys.executable, "-W", "ignore", __file__, "--rank"], capture_output=True, text=True).stdout.strip(), flush=True)
else:                                                    # stage 2: current application
    sys.path.insert(0, os.path.join(H, "..", "backend"))
    from app.core.scoring_engine import ScoringEngine
    from app.core.issue_extractor import extract
    A, B = [], []
    for issue, as_of, prof, truth, rr in pickle.load(open(f"{H}/parity_app.tmp", "rb")):
        e = ScoringEngine(); e.fit("r", prof); x = extract(issue); x["evaluation_as_of"] = as_of
        rk = [r["developer"] for r in e.rank(x, prof)]
        A.append(1 / (1 + min(rk.index(d) for d in truth if d in rk))); B.append(rr)
    A, B = np.array(A), np.array(B)
    print(f"n={len(A)} MRR app={A.mean():.4f} research={B.mean():.4f} identical={(abs(A - B) < 1e-9).sum()}")
