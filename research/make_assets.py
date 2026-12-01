import json, os, numpy as np, matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
H = os.path.dirname(os.path.abspath(__file__)); P = os.path.join(H, "..", "report and paper", "revised_paper"); os.makedirs(P, exist_ok=True)
J = json.load(open(f"{H}/results.json")); X = json.load(open(f"{H}/extra.json")); w = lambda n, s: open(f"{P}/{n}", "w", encoding="utf8").write(s)
BL, OR, INK, GR = "#2a78d6", "#eb6834", "#222222", "#8a8a86"
plt.rcParams.update({"font.family": "serif", "font.serif": ["Times New Roman"], "font.size": 8, "axes.edgecolor": GR, "axes.linewidth": .6, "text.color": INK, "axes.labelcolor": INK, "pdf.fonttype": 42})
S, R, N90 = "Shipped (6 signals)", "Revised signals, cross-project", "Most frequent (90 d)"
# dataset
t = J["table"]; order = sorted(t, key=lambda r: -t[r]["linked"])
rows = [f"{r.replace('_', chr(92) + '_')} & {v['issues']:,} & {v['prs']:,} & {v['linked']:,} & {v['test']} & {v['elig']} & {v['cov']:.1f} & {v['cands']:.0f} & {v['selff']:.1f} & {v['topshare']:.1f} \\\\" for r in order for v in [t[r]]]
T = {k: sum(v[k] for v in t.values()) for k in ("issues", "prs", "linked", "test", "elig", "val")}
rows.append(f"\\midrule Total / macro mean & {T['issues']:,} & {T['prs']:,} & {T['linked']:,} & {T['test']:,} & {T['elig']:,} & {X['macro_cov']:.1f} & -- & {X['macro_self']:.1f} & {J['acttop']:.1f} \\\\")
w("tab_data.tex", "\n".join(rows)); print("val total", T)
# main
def row(k, lab):
    a = J["res"][k]; s = J["strat"].get(k); o = f"{s['self'][3]:.3f} & {s['other'][3]:.3f}" if s else "-- & --"
    return f"{lab} & {a[0]:.1f} & {a[1]:.1f} & {a[2]:.1f} & {a[3]:.3f} & {o} \\\\"
groups = [("Baselines", [("Random", "Random ranking (expected)"), ("TF-IDF profile", "TF-IDF developer profile"), ("Naive Bayes", "Naive Bayes"), ("Linear SVM", "Linear SVM"), ("Last active", "Last active"), ("Embedding kNN", "Embedding $k$NN"), ("Most frequent (all)", "Most resolved, all time"), ("TF-IDF kNN", "TF-IDF $k$NN"), (N90, "Most resolved, last 90 days")]),
          ("GitAssign, original signals", [(S, "Shipped weights"), ("Original signals, tuned per project", "Weights tuned per project"), ("Original signals, cross-project", "Weights tuned cross-project")]),
          ("GitAssign-R, revised signals", [("Revised signals, tuned per project", "Weights tuned per project"), (R, "Weights tuned cross-project"), ("Revised + embedding, cross-project", "Cross-project + embedding")]),
          ("Diagnostic (uses reporter identity)", [("Reporter, then freq. 90 d", "Reporter first, then 90-day")])]
w("tab_main.tex", "\n\\midrule\n".join("\\multicolumn{7}{l}{\\textit{" + g + "}} \\\\\n" + "\n".join(row(*x) for x in l) for g, l in groups))
# diffs
f = lambda x: f"${x:+.3f}$"; p = lambda x: "$<$.001" if x < .001 else f"{x:.3f}".lstrip("0")
lab = {S: "Shipped", R: "Revised-X", N90: "90-day freq.", "Original signals, cross-project": "Original-X", "Revised signals, tuned per project": "Revised-own", "Revised + embedding, cross-project": "Revised-X+emb", "TF-IDF profile": "TF-IDF profile", "Most frequent (all)": "All-time freq.", "Last active": "Last active"}
def drow(d): return f"{lab.get(d['a'], d['a'])} vs.\\ {lab.get(d['b'], d['b'])} & {f(d['d'])} & [{f(d['lo'])}, {f(d['hi'])}] & {d['win']}/{d['lose']} & {d['sigwin']}/{d['siglose']} & {p(d['prepo'])} \\\\".replace("kNN", "$k$NN")
w("tab_diff.tex", "\n".join(drow(d) for d in J["diff"][:16]))
def arow(d, l): return f"{l} & {f(d['d'])} & [{f(d['lo'])}, {f(d['hi'])}] & {d['win']}/{d['lose']} & {d['sigwin']}/{d['siglose']} \\\\"
D = {(d["a"], d["b"]): d for d in J["diff"]}
L = ["\\multicolumn{5}{l}{\\textit{(a) Incremental configurations}} \\\\"] + [arow(D[("Ablation " + b, "Ablation " + a)], f"{a} $\\to$ {b}: {n}") for a, b, n in (("A", "B", "+ component"), ("B", "C", "+ file"), ("C", "D", "+ recency"), ("D", "E", "+ past-issue"))]
L += ["\\midrule \\multicolumn{5}{l}{\\textit{(b) Contribution in shipped model (full $-$ without)}} \\\\"] + [arow(D[(S, f"Shipped - {n}")], n.capitalize()) for n in ("text", "past-issue", "component", "file", "recency", "workload")]
L += ["\\midrule \\multicolumn{5}{l}{\\textit{(c) One implementation change (variant $-$ shipped)}} \\\\"] + [arow(D[(f"Shipped, {k}", S)], l) for k, l in (("leaky labels", "Final labels (leaky)"), ("corpus-IDF past", "Corpus IDF in $P$"), ("max past", "Maximum, corpus IDF in $P$"), ("repaired file match", "Repaired file match"))]
w("tab_abl.tex", "\n".join(L))
cols = ["TF-IDF profile", "Linear SVM", S, "Original signals, cross-project", N90, R, "Revised + embedding, cross-project"]
def pr(r):
    v = [J["per"][c][r][3] for c in cols]; m = max(v); return f"{r.split('/')[1]} & " + " & ".join((f"\\textbf{{{x:.3f}}}" if x == m else f"{x:.3f}") for x in v) + " \\\\"
w("tab_repo.tex", "\n".join(pr(r) for r in order) + "\n\\midrule Macro mean & " + " & ".join(f"{J['res'][c][3]:.3f}" for c in cols) + " \\\\")
W = J["weights"]; nm = dict(T="$T$", P="$P$", C0="$C$", F="$F$", R="$R$", W="$W$", kn="$K$", Ffix="$F'$", A90="$A_{90}$", Aall="$A$", em="$E$"); sh = dict(T=.3, P=.2, C0=.15, F=.1, R=.05, W=.05)
fs = ["T", "P", "C0", "F", "Ffix", "R", "W", "kn", "A90", "Aall", "em"]
def wr(l, d): return l + " & " + " & ".join(f"{d[k]:.2f}" if k in d else "--" for k in fs) + " \\\\"
w("tab_w.tex", " & " + " & ".join(nm[k] for k in fs) + " \\\\ \\midrule\n" + "\n".join([wr("Shipped", sh)] + [wr(l, dict(zip(W[k]["feats"], W[k]["loro_mean"]))) for k, l in (("orig", "Original-X"), ("rev", "Revised-X"), ("reve", "Revised-X+emb"))]))
# figures
sel = [("TF-IDF profile", "TF-IDF profile"), (S, "GitAssign shipped"), ("Linear SVM", "Linear SVM"), ("Last active", "Last active"), ("Embedding kNN", "Embedding kNN"), ("Most frequent (all)", "All-time frequency"), ("TF-IDF kNN", "TF-IDF kNN"), ("Original signals, cross-project", "GitAssign re-weighted"), (N90, "90-day frequency"), (R, "GitAssign-R"), ("Revised + embedding, cross-project", "GitAssign-R + emb.")]
fig, ax = plt.subplots(figsize=(3.45, 2.75))
for i, (k, l) in enumerate(sel):
    s, o = J["strat"][k]["self"][3], J["strat"][k]["other"][3]; ax.plot([s, o], [i, i], color="#cfcfca", lw=1.5, zorder=1)
    ax.scatter(o, i, s=30, color=BL, zorder=3, edgecolor="w", lw=.8, label="Other-fixed issues" if i == 0 else None); ax.scatter(s, i, s=30, marker="s", color=OR, zorder=2, edgecolor="w", lw=.8, label="Self-fixed issues" if i == 0 else None)
ax.set_yticks(range(len(sel)), [l for _, l in sel]); ax.set_xlabel("Macro MRR"); ax.set_xlim(.1, .6); ax.grid(axis="x", color="#e7e7e3", lw=.5); ax.set_axisbelow(True)
for s in ("top", "right", "left"): ax.spines[s].set_visible(False)
ax.tick_params(length=0); ax.legend(frameon=False, loc="lower right", fontsize=7, handletextpad=.1); fig.tight_layout(pad=.3); fig.savefig(f"{P}/fig_mrr.pdf"); fig.savefig(f"{H}/fig_mrr.png", dpi=160)
fr = np.array(X["frontier"]); fig, ax = plt.subplots(figsize=(3.45, 2.2))
ax.plot(fr[:, 2], fr[:, 1], "-o", color=BL, lw=1.6, ms=5, mec="w", mew=.7)
for l, m, c, _ in fr:
    if l in (0, .1, .2, .3, .6): ax.annotate(f"$\\lambda$={l:g}", (c, m), textcoords="offset points", xytext=(5, -9), fontsize=7)
c, _ = J["conc"][N90]; ax.scatter(c, J["res"][N90][3], marker="s", s=32, color=OR, zorder=3); ax.annotate("90-day frequency", (c, J["res"][N90][3]), textcoords="offset points", xytext=(8, -3), ha="left", fontsize=7)
c, _ = J["conc"][S]; ax.axvline(J["acttop"], color=GR, lw=.8, ls=":"); ax.text(J["acttop"] + .6, .55, "actual share", fontsize=7, color=INK, va="top")
ax.set_xlabel("First-place suggestions naming the most-suggested person (%)"); ax.set_ylabel("Macro MRR"); ax.set_xlim(34, 76); ax.set_ylim(.26, .56); ax.grid(color="#e7e7e3", lw=.5); ax.set_axisbelow(True); ax.tick_params(length=0)
for s in ("top", "right"): ax.spines[s].set_visible(False)
fig.tight_layout(pad=.3); fig.savefig(f"{P}/fig_front.pdf"); fig.savefig(f"{H}/fig_front.png", dpi=160)
