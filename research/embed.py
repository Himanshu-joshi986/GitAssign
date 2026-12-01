import sys, os, numpy as np
from replay import build, HERE
from fastembed import TextEmbedding
m = TextEmbedding("BAAI/bge-small-en-v1.5", threads=12); os.makedirs(f"{HERE}/out", exist_ok=True)
for r in sys.argv[1:]:
    f = f"{HERE}/out/{r.replace('/', '__')}.emb.npy"
    if os.path.exists(f): continue
    t = [x["text"][:1200] for x in build(r)[2]]
    e = np.array(list(m.embed(t, batch_size=32)), dtype=np.float32); np.save(f, e); print(r, e.shape, flush=True)
