"""End-to-end check: does the production ScoringEngine yield the same reciprocal ranks (T, P, R at shipped weights) as replay?"""
import json, sys, datetime as dt, numpy as np
import replay
from app.core.scoring_engine import ScoringEngine
iso = lambda s: dt.datetime.fromtimestamp(s, dt.timezone.utc).isoformat()
for repo in sys.argv[1:]:
    out, _, (L, X, cv) = replay.run(repo); I, P, _, _ = replay.build(repo); idx = {x["n"]: x for x in L}; A = []; B = []
    for o in [o for o in out if o["elig"]][::10]:
        h = {}
        for x in sorted([x for x in L if x["known"] < o["t"]], key=lambda x: x["known"], reverse=True):
            for d in x["devs"]: h.setdefault(d, []).append(x["text"])
        last = {d: m for m, d, _ in P if m < o["t"]}
        pr = [dict(username=d, resolved_text=" ".join(h.get(d, []))[:50000], resolved_issues_json=json.dumps(h.get(d, [])[:100]),
                   last_active=iso(last[d])) for d in o["cands"]]
        e = ScoringEngine(); e.fit("r", pr)
        rk = [x["developer"] for x in e.rank(dict(repo="r", text=idx[o["n"]]["text"], evaluation_as_of=iso(o["t"])), pr)]
        A.append(1 / (1 + min(rk.index(d) for d in o["truth"] if d in rk)))
        F = o["F"]; s = np.round(.3 * F["T"] + .2 * F["P"] + .05 * F["R"], 4)
        q = sorted(range(len(s)), key=lambda j: (-s[j], o["cands"][j].casefold())); rk = [o["cands"][j] for j in q]
        B.append(1 / (1 + min(rk.index(d) for d in o["truth"] if d in rk)))
    A, B = np.array(A), np.array(B); print(repo, "n", len(A), "MRR prod", A.mean().round(4), "replay", B.mean().round(4), "identical RR", (np.abs(A - B) < 1e-9).mean().round(3), flush=True)
