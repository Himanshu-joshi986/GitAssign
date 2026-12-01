"""Check the vectorised T/P/R signals against the production ScoringEngine."""
import json, sys, datetime as dt
import replay
from app.core.scoring_engine import ScoringEngine

iso = lambda s: dt.datetime.fromtimestamp(s, dt.timezone.utc).isoformat()
for repo in sys.argv[1:]:
    out, _, (L, X, cv) = replay.run(repo); I, P, _, _ = replay.build(repo)
    idx = {x["n"]: x for x in L}; worst = {"T": 0, "P": 0, "R": 0}; n = 0; big = 0; same = qn = 0
    for o in [o for o in out if o["elig"]][::15]:
        h = {}
        for x in sorted([x for x in L if x["known"] < o["t"]], key=lambda x: x["known"], reverse=True):
            for d in x["devs"]: h.setdefault(d, []).append(x["text"])
        last = {d: m for m, d, _ in P if m < o["t"]}
        pr = [dict(username=d, resolved_text=" ".join(h.get(d, []))[:50000],
                   resolved_issues_json=json.dumps(h.get(d, [])[:100]), last_active=iso(last[d])) for d in o["cands"]]
        e = ScoringEngine(); e.fit("r", pr)
        for j, p in enumerate(pr):
            s = e.score(dict(repo="r", text=idx[o["n"]]["text"], evaluation_as_of=iso(o["t"])), p); n += 1
            for k, f in (("T", "s1_text"), ("P", "s2_past"), ("R", "s5_recency")):
                big += abs(s[f] - o["F"][k][j]) > 1e-3
                worst[k] = max(worst[k], abs(s[f] - o["F"][k][j]))
    print(repo, "pairs", n, "max abs diff", worst, "diffs>1e-3:", int(big))
