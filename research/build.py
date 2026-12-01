"""Refresh assets, inline the generated tables into paper.tex, compile to PDF, render page previews."""
import re, os, subprocess, shutil, zipfile, glob, sys
H = os.path.dirname(os.path.abspath(__file__)); D = os.path.join(H, "..", "report and paper", "revised_paper")
subprocess.run([sys.executable, f"{H}/make_assets.py"], check=True)
p = f"{D}/paper.tex"; s = open(p, encoding="utf8").read()
a = s.find(r"\textit{Answer:} the shipped model beats the weak")
if a >= 0:
    s = s[:a] + r"\textit{Answer:} the shipped model beats the weak baseline of the pilot and, on the macro average, loses to every other non-random baseline." + s[s.index("\n", a):]
s = s.replace("\n\\\\[-1ex]\\bottomrule", "\n\\bottomrule")
for t in re.findall(r"\\input\{(tab_\w+\.tex)\}", s):
    x = open(f"{D}/{t}", encoding="utf8").read().rstrip(); x = f"%BEGIN {t}\n{x}\n%END {t}"
    s = s.replace("\\input{%s}" % t, x)
open(p, "w", encoding="utf8").write(s)
for f in glob.glob(f"{D}/tab_*.tex"): os.remove(f)
r = subprocess.run([f"{H}/.tools/tectonic/tectonic.exe", "-k", "--keep-logs", "paper.tex"], cwd=D, capture_output=True, text=True, errors="replace")
print("exit", r.returncode); log = open(f"{D}/paper.log", errors="replace").read() if os.path.exists(f"{D}/paper.log") else r.stderr
print("\n".join(l for l in log.splitlines() if re.search(r"^!|Overfull|undefined|multiply", l)))
if r.returncode: sys.exit(r.stderr[-1500:])
os.remove(f"{D}/paper.log"); out = os.path.join(D, "..", "GitAssign_Revised_Paper.pdf"); shutil.move(f"{D}/paper.pdf", out)
with zipfile.ZipFile(os.path.join(D, "..", "GitAssign_Revised_Paper_Overleaf.zip"), "w") as z:
    for f in ("paper.tex", "fig_mrr.pdf", "fig_front.pdf"): z.write(f"{D}/{f}", f)
import pymupdf
d = pymupdf.open(out); print("pages", len(d))
for i, g in enumerate(d): g.get_pixmap(dpi=95).save(f"{H}/pg{i + 1}.png")
