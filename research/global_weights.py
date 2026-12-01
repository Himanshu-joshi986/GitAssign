import io,contextlib,json
with contextlib.redirect_stdout(io.StringIO()):
    from analyze import *
sc=lw(REV,np.round(json.load(open(f"{HERE}/results.json"))["weights"]["rev"]["glob"],4))
RK["g"]={r:ranks(sc,r) for r in REPOS}
d=diff("g","Most frequent (90 d)");do=diff("g","Most frequent (90 d)",mask=oth)
json.dump(dict(m=list(map(float,macro("g"))),d=d,do=do,lost=[r for r in REPOS if (1/RK["g"][r]).mean()<(1/RK["Most frequent (90 d)"][r]).mean()]),open(f"{HERE}/global.json","w"))
print(open(f"{HERE}/global.json").read())
