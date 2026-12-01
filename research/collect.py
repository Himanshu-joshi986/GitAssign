"""Collect public issue / PR history (read-only) via the GitHub GraphQL API, using the local gh login.
One gzip JSONL per repo and kind; resumable at the (repo, kind) level."""
import subprocess, json, gzip, sys, os, time
from concurrent.futures import ThreadPoolExecutor
HERE=os.path.dirname(os.path.abspath(__file__)); OUT=os.path.join(HERE,"data")
START="2020-01-01T00:00:00Z"; END="2026-11-30T00:00:00Z"
REPOS="""pallets/click pytest-dev/pytest scrapy/scrapy scikit-learn/scikit-learn matplotlib/matplotlib
eslint/eslint prettier/prettier vitejs/vite cli/cli hashicorp/terraform JabRef/jabref tokio-rs/tokio
rust-lang/rust-clippy dotnet/efcore""".split()
Q={"issues":"""query($o:String!,$n:String!,$c:String,$k:Int!){repository(owner:$o,name:$n){x:issues(first:$k,after:$c,orderBy:{field:CREATED_AT,direction:DESC}){
 pageInfo{hasNextPage endCursor} nodes{number title body state stateReason createdAt closedAt author{login __typename} labels(first:30){nodes{name}}
 timelineItems(first:40,itemTypes:[LABELED_EVENT,UNLABELED_EVENT,ASSIGNED_EVENT,UNASSIGNED_EVENT]){nodes{__typename
 ...on LabeledEvent{createdAt label{name}} ...on UnlabeledEvent{createdAt label{name}}
 ...on AssignedEvent{createdAt assignee{...on User{login}}} ...on UnassignedEvent{createdAt assignee{...on User{login}}}}}}}}}""",
"prs":"""query($o:String!,$n:String!,$c:String,$k:Int!){repository(owner:$o,name:$n){x:pullRequests(first:$k,after:$c,states:MERGED,orderBy:{field:CREATED_AT,direction:DESC}){
 pageInfo{hasNextPage endCursor} nodes{number title body createdAt mergedAt author{login __typename} mergedBy{login}
 files(first:60){nodes{path}} closingIssuesReferences(first:10){nodes{number repository{nameWithOwner}}}}}}}"""}
def gql(q,v):
    for a in range(12):
        p=subprocess.run(["gh","api","graphql","--input","-"],input=json.dumps({"query":q,"variables":v}).encode(),capture_output=True)
        try:
            d=json.loads(p.stdout)
            if d.get("data",{}).get("repository") and not d.get("errors"): return d["data"]["repository"]["x"]
            err=str(d)[:200]
        except Exception: err=p.stderr.decode(errors="replace")[:200]
        if "rate limit" in err.lower(): time.sleep(120)
        else: v["k"]=max(10,v["k"]//2); time.sleep(3+3*a)
        print("retry",v["o"],v["k"],err,flush=True)
    raise RuntimeError(err)
def job(t):
    repo,kind=t; o,n=repo.split("/"); f=f"{OUT}/{o}__{n}.{kind}.jsonl.gz"
    if os.path.exists(f): return
    rows=[];c=None;k=50
    while True:
        v=dict(o=o,n=n,c=c,k=k); x=gql(Q[kind],v); k=min(50,v["k"]+10)
        nodes=[r for r in x["nodes"] if r]
        rows+=[r for r in nodes if START<=r["createdAt"]<END]; c=x["pageInfo"]["endCursor"]
        if not x["pageInfo"]["hasNextPage"] or (nodes and nodes[-1]["createdAt"]<START): break
    with gzip.open(f+".tmp","wt",encoding="utf8") as g:
        for r in rows: g.write(json.dumps(r)+"\n")
    os.replace(f+".tmp",f); print("DONE",repo,kind,len(rows),flush=True)
def safe(t):
    try: job(t)
    except Exception as e: print("FAIL",t,e,flush=True)
if __name__=="__main__":
    ts=[(r,k) for r in REPOS for k in Q]
    with ThreadPoolExecutor(5) as ex: list(ex.map(safe,ts))
    print("ALL DONE")
