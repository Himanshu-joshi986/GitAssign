"""Every 3-decimal number / listed claim in the prose must be traceable to results.json or extra.json."""
import json, re, os
H = os.path.dirname(os.path.abspath(__file__)); J = json.load(open(f"{H}/results.json")); X = json.load(open(f"{H}/extra.json"))
vals = []
def walk(o):
    if isinstance(o, dict): [walk(v) for v in o.values()]
    elif isinstance(o, list): [walk(v) for v in o]
    elif isinstance(o, (int, float)) and not isinstance(o, bool): vals.append(abs(float(o)))
walk(J); walk(X); [walk(json.load(open(f'{H}/{n}.json'))) for n in ('compare', 'robust', 'global')]; pool = {f"{v:.3f}" for v in vals} | {f"{v:.1f}" for v in vals}
s = open(f"{H}/../report and paper/revised_paper/paper.tex", encoding="utf8").read().split(r"\begin{thebibliography}")[0]
s = re.sub(r"%BEGIN.*?%END", "", s, flags=re.S)
bad = [(n, s[max(0, m.start() - 50):m.end() + 15].replace("\n", " ")) for m in re.finditer(r"(?<![\d.])\d?\.\d{3}(?!\d)|(?<![\d.])\d+\.\d\\%", s) for n in [m.group().replace("\\%", "")] if (n if n[0] != "." else "0" + n) not in pool]
print("untraced:", *bad, sep="\n  ")
