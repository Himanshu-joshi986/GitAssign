"""Head-to-head competitors on the leak-free replay (re-implementations, not the authors' code).
 bm25  : BM25 nearest-neighbour voting (k=20), updated per issue
 rnn   : BiLSTM + attention classifier (DeepTriage family)
 gcn   : LightGCN over issue-developer graph with frozen BGE issue embeddings (NCGBT/PCG family)
 bert  : fine-tuned DistilRoBERTa classifier (transformer family)
Learned models are retrained at the start of each of 3 chunks of val and of test on everything KNOWN before the chunk.
Scores at several epoch checkpoints are stored; the checkpoint is later chosen on validation macro MRR only."""
import sys, os, pickle, math, time, re, random
import numpy as np, scipy.sparse as sp
from sklearn.feature_extraction.text import CountVectorizer
from replay import build, HERE
import torch, torch.nn as nn, torch.nn.functional as Fn
dev = "cuda"; CK = dict(rnn=(10, 20, 40), gcn=(50, 100, 200), bert=(3, 6, 10))


def seed():
    random.seed(0); np.random.seed(0); torch.manual_seed(0); torch.cuda.manual_seed_all(0)


def targets(L, tr):
    names = sorted({d for k in tr for d in L[k]["devs"]}); ix = {d: j for j, d in enumerate(names)}
    Y = torch.zeros(len(tr), len(names))
    for a, k in enumerate(tr):
        for d in L[k]["devs"]: Y[a, ix[d]] = 1 / len(L[k]["devs"])
    return names, Y.to(dev)


class RNN(nn.Module):
    def __init__(s, V, n):
        super().__init__(); s.e = nn.Embedding(V, 128, padding_idx=0); s.r = nn.LSTM(128, 128, batch_first=True, bidirectional=True)
        s.a = nn.Linear(256, 1); s.d = nn.Dropout(.5); s.o = nn.Linear(256, n)

    def forward(s, x):
        h, _ = s.r(s.d(s.e(x))); w = s.a(torch.tanh(h)).squeeze(-1).masked_fill(x == 0, -1e4).softmax(-1)
        return s.o(s.d((w.unsqueeze(-1) * h).sum(1)))


def fit_rnn(L, tr, te):
    tok = [re.findall(r"[a-z_]{2,}", L[k]["text"].lower())[:200] or ["empty"] for k in tr + te]; c = {}
    for t in tok[:len(tr)]:
        for w in t: c[w] = c.get(w, 0) + 1
    voc = {w: i + 2 for i, w in enumerate(sorted([w for w in c if c[w] > 1], key=lambda w: (-c[w], w))[:20000])}
    X = torch.zeros(len(tok), 200, dtype=torch.long)
    for i, t in enumerate(tok): X[i, :len(t)] = torch.tensor([voc.get(w, 1) for w in t])
    X = X.to(dev); names, Y = targets(L, tr); seed(); m = RNN(len(voc) + 2, len(names)).to(dev); op = torch.optim.Adam(m.parameters(), 1e-3); out = {}
    for ep in range(1, max(CK["rnn"]) + 1):
        m.train()
        for b in torch.randperm(len(tr)).split(64):
            loss = Fn.cross_entropy(m(X[b.to(dev)]), Y[b.to(dev)]); op.zero_grad(); loss.backward(); nn.utils.clip_grad_norm_(m.parameters(), 1); op.step()
        if ep in CK["rnn"]:
            m.eval()
            with torch.no_grad(): out[ep] = torch.cat([m(x).log_softmax(-1) for x in X[len(tr):].split(128)]).cpu().numpy()
    return names, out


def fit_gcn(L, tr, te, E):
    names, Y = targets(L, tr); n, D = len(tr), len(names); Xi = torch.tensor(E[tr]).to(dev); Xt = torch.tensor(E[te]).to(dev)
    A = (Y > 0).float(); A = A / (A.sum(1, keepdim=True).sqrt().clamp(min=1)) / (A.sum(0, keepdim=True).sqrt().clamp(min=1)); seed()
    P = nn.Sequential(nn.Linear(E.shape[1], 128), nn.Dropout(.2)).to(dev); U = nn.Parameter(torch.randn(D, 128, device=dev) * .1)
    op = torch.optim.Adam(list(P.parameters()) + [U], 5e-3, weight_decay=1e-5); out = {}

    def devemb(x):
        i0, u0 = x, U; us = [u0]
        for _ in range(2): i0, u0 = A @ u0, A.T @ i0; us.append(u0)
        return Fn.normalize(sum(us) / 3, dim=-1)
    for ep in range(1, max(CK["gcn"]) + 1):
        P.train(); x = P(Xi); loss = Fn.cross_entropy(Fn.normalize(x, dim=-1) @ devemb(x).T / .1, Y); op.zero_grad(); loss.backward(); op.step()
        if ep in CK["gcn"]:
            P.eval()
            with torch.no_grad(): out[ep] = (Fn.normalize(P(Xt), dim=-1) @ devemb(P(Xi)).T).cpu().numpy()
    return names, out


def fit_bert(L, tr, te):
    from transformers import AutoTokenizer, AutoModelForSequenceClassification, logging
    logging.set_verbosity_error(); M = "distilroberta-base"; tk = AutoTokenizer.from_pretrained(M); names, Y = targets(L, tr); seed()
    m = AutoModelForSequenceClassification.from_pretrained(M, num_labels=len(names)).to(dev)
    enc = tk([L[k]["text"][:3000] for k in tr + te], truncation=True, max_length=192)["input_ids"]
    head = [p for n, p in m.named_parameters() if n.startswith("classifier")]; body = [p for n, p in m.named_parameters() if not n.startswith("classifier")]
    op = torch.optim.AdamW([{"params": body, "lr": 4e-5}, {"params": head, "lr": 1e-3}]); EP = max(CK["bert"]); bs = 16
    steps = EP * math.ceil(len(tr) / bs); sch = torch.optim.lr_scheduler.LambdaLR(op, lambda s: min((s + 1) / (.1 * steps), max(.05, 1 - s / steps)))
    sc = torch.amp.GradScaler("cuda"); out = {}

    def batch(ids):
        mx = max(len(enc[i]) for i in ids); x = torch.full((len(ids), mx), tk.pad_token_id)
        for a, i in enumerate(ids): x[a, :len(enc[i])] = torch.tensor(enc[i])
        return x.to(dev), (x != tk.pad_token_id).long().to(dev)
    for ep in range(1, EP + 1):
        m.train()
        for b in torch.randperm(len(tr)).split(bs):
            x, a = batch(b.tolist())
            with torch.autocast("cuda", dtype=torch.float16): loss = Fn.cross_entropy(m(input_ids=x, attention_mask=a).logits, Y[b.to(dev)])
            op.zero_grad(); sc.scale(loss).backward(); sc.unscale_(op); nn.utils.clip_grad_norm_(m.parameters(), 1); sc.step(op); sc.update(); sch.step()
        if ep in CK["bert"]:
            m.eval(); r = []
            with torch.no_grad():
                for s in range(0, len(te), 64):
                    x, a = batch(list(range(len(tr) + s, min(len(tr) + s + 64, len(tr) + len(te)))))
                    r.append(m(input_ids=x, attention_mask=a).logits.float().log_softmax(-1).cpu())
            out[ep] = torch.cat(r).numpy()
    del m; torch.cuda.empty_cache(); return names, out


def bm25(L, o, pos, X, known):
    M = X[known]; dl = np.asarray(M.sum(1)).ravel(); q = X[[pos]].indices; S = M[:, q].tocoo(); df = np.bincount(S.col, minlength=len(q))
    idf = np.log(1 + (len(known) - df + .5) / (df + .5)); v = idf[S.col] * S.data * 2.2 / (S.data + 1.2 * (.25 + .75 * dl[S.row] / max(dl.mean(), 1)))
    s = np.bincount(S.row, v, minlength=len(known)); r = np.zeros(len(o["cands"])); ci = {d: j for j, d in enumerate(o["cands"])}
    for j in np.argsort(-s, kind="stable")[:20]:
        for d in L[known[j]]["devs"]:
            if d in ci: r[ci[d]] += s[j]
    return r


if __name__ == "__main__":
    os.makedirs(f"{HERE}/neural", exist_ok=True)
    for repo in sys.argv[1:]:
        s = repo.replace("/", "__"); f = f"{HERE}/neural/{s}.pkl"
        if os.path.exists(f): continue
        t0 = time.time(); L = build(repo)[2]; E = np.load(f"{HERE}/out/{s}.emb.npy"); out, _ = pickle.load(open(f"{HERE}/out/{s}.pkl", "rb"))
        pos = {x["n"]: k for k, x in enumerate(L)}; X = CountVectorizer(stop_words="english").fit_transform([x["text"] for x in L]).tocsr(); R = {}
        for split in ("val", "test"):
            O = [o for o in out if o["elig"] and o["split"] == split]
            for o in O:
                known = [k for k in range(len(L)) if L[k]["known"] < o["t"]]
                R[o["n"]] = {"bm25": bm25(L, o, pos[o["n"]], X, known)}
            for ch in np.array_split(np.arange(len(O)), 3):
                if not len(ch): continue
                c = [O[i] for i in ch]; cut = c[0]["t"]; tr = [k for k in range(len(L)) if L[k]["known"] < cut]; te = [pos[o["n"]] for o in c]
                for nm, (names, sc) in dict(rnn=fit_rnn(L, tr, te), gcn=fit_gcn(L, tr, te, E), bert=fit_bert(L, tr, te)).items():
                    for ep, M in sc.items():
                        for a, o in enumerate(c):
                            v = dict(zip(names, M[a])); lo = float(M[a].min()) - 1
                            R[o["n"]][f"{nm}@{ep}"] = np.array([v.get(d, lo) for d in o["cands"]], dtype=np.float32)
        pickle.dump(R, open(f, "wb")); print(repo, round(time.time() - t0), "s", flush=True)
