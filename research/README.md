# Replication package
Order: `collect.py` (needs `gh` login) -> `embed.py <repos>` -> `replay.py <repos>` -> `analyze.py` -> `extra.py` -> `build.py`.
`repos.txt` lists the repositories. `parity.py` / `parity_rank.py` compare replay with the production scorer; `check_prose.py` traces numbers in the text.
Results: `results.json`, `extra.json`, `analysis.txt`. Dependencies: numpy scipy scikit-learn matplotlib fastembed pymupdf; Tectonic 0.17.
`data/` and `out/` contain public GitHub text and logins: do not publish without reviewing privacy and terms.
After analyze.py/extra.py: neural.py -> compare.py -> robust.py (needs torch cu124, transformers, lightgbm). lit/ holds third-party PDFs: do not publish.
