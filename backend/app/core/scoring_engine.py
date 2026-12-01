"""
Six-signal deterministic scoring engine.
All weights come from config/weights.json — no model training.
"""
import json, os, math
from datetime import datetime, timezone
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import numpy as np

from app.core.domain_taxonomy import domain_match, domains_to_weights

def _resolve_weights_path() -> str:
    raw = os.environ.get("WEIGHTS_PATH", "config/weights.json")
    if os.path.isabs(raw) and os.path.exists(raw):
        return raw
    backend = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    candidate = os.path.join(backend, raw if not os.path.isabs(raw) else os.path.basename(raw))
    if os.path.exists(candidate):
        return candidate
    if os.path.exists(raw):
        return raw
    return candidate

CONFIG_PATH = _resolve_weights_path()

DEFAULT_WEIGHTS = {
    "w1_text_similarity": 0.35,
    "w2_past_issue_similarity": 0.25,
    "w3_component_overlap": 0.15,
    "w4_file_affinity": 0.15,
    "w5_recency": 0.05,
    "w6_workload_penalty": 0.05,
    # Kept at 0.0 in defaults so old configs (and ablation runs without a
    # domain cache) reproduce the pre-domain ranking exactly.
    "w7_domain_match": 0.0,
    "capacity_limit": 3,
    # "linear-v1" = original score; "gitassign-r" = revised ranker (see rank()).
    "ranker": "linear-v1",
}

# GitAssign-R weights: selected on validation data of 14 repositories
# (research/analyze.py, TUNED["rev"]["glob"]), never on test data.
DEFAULT_REVISED_WEIGHTS = {
    "text": 0.0180, "neighbors": 0.1042, "component": 0.0496, "file": 0.2457,
    "recency": 0.3196, "workload": 0.0061, "active_90d": 0.1483, "history": 0.1085,
    # The AI domain signal was not part of the evaluation, so it is off by default.
    "domain": 0.0,
}
NEIGHBORS = 20

def load_weights() -> dict:
    """File values merge over the defaults so partial configs never KeyError."""
    weights = dict(DEFAULT_WEIGHTS)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH) as f:
                weights.update(json.load(f))
        except (ValueError, OSError) as e:
            print(f"[weights] failed to load {CONFIG_PATH}: {e}")
    return weights

# --- Individual signal functions ---

def text_similarity(issue_text: str, developer_resolved_text: str, vectorizer=None) -> float:
    """TF-IDF cosine similarity between issue text and developer's resolved issue corpus."""
    if not issue_text.strip() or not developer_resolved_text.strip():
        return 0.0
    try:
        docs = [issue_text, developer_resolved_text]
        if vectorizer is not None and hasattr(vectorizer, "vocabulary_") and vectorizer.vocabulary_ is not None:
            # Use pre-fitted corpus vectorizer (transform only — no leak / re-fit)
            matrix = vectorizer.transform(docs)
        else:
            vec = vectorizer or TfidfVectorizer(max_features=5000, stop_words="english")
            matrix = vec.fit_transform(docs)
        sim = cosine_similarity(matrix[0:1], matrix[1:2])[0][0]
        return float(sim)
    except Exception:
        return 0.0

def past_issue_similarity(issue_text: str, past_issues: list) -> float:
    """Average cosine similarity between this issue and each of developer's past resolved issues."""
    if not past_issues or not issue_text.strip():
        return 0.0
    scores = []
    for past in past_issues[:50]:  # cap at 50
        if past.strip():
            scores.append(text_similarity(issue_text, past))
    return float(np.mean(scores)) if scores else 0.0

def component_overlap(issue_components: list, dev_components: dict) -> float:
    """Fraction of issue's components in which developer has activity."""
    if not issue_components:
        return 0.0
    hits = sum(1 for c in issue_components if c in dev_components)
    return hits / len(issue_components)

def file_affinity(mentioned_files: list, dev_files: dict) -> float:
    """Normalised developer commit frequency on files mentioned in the issue."""
    if not mentioned_files or not dev_files:
        return 0.0
    total_commits = sum(dev_files.values()) or 1
    hits = sum(dev_files.get(f, 0) for f in mentioned_files)
    # Normalise by total so it is in [0, 1]
    return min(hits / total_commits, 1.0)

def recency_score(last_active: str, half_life_days: int = 60, reference_time: str = None) -> float:
    """Exponential decay: 1.0 if active today, 0.5 after half_life_days, etc."""
    if not last_active:
        return 0.0
    try:
        last = datetime.fromisoformat(last_active.replace("Z", "+00:00"))
        now = datetime.fromisoformat(reference_time.replace("Z", "+00:00")) if reference_time else datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        days_ago = (now - last).days
        if days_ago < 0:
            return 0.0
        return math.exp(-math.log(2) * days_ago / half_life_days)
    except Exception:
        return 0.0

def basename_changes(mentioned_files: list, dev_files: dict) -> float:
    """log(1 + changes) to files whose basename is mentioned, ignoring case."""
    names = {f.rsplit("/", 1)[-1].lower() for f in mentioned_files}
    if not names:
        return 0.0
    return math.log1p(sum(n for f, n in dev_files.items() if f.rsplit("/", 1)[-1].lower() in names))

def _parse_time(value: str):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

def resolved_within(profile: dict, days: int = 90, reference_time: str = None) -> int:
    """Number of the developer's resolved issues closed in the last `days` days."""
    now = _parse_time(reference_time) or datetime.now(timezone.utc)
    count = 0
    for item in json.loads(profile.get("evidence_json") or "[]"):
        closed = _parse_time(item.get("closed_at", ""))
        if closed and 0 <= (now - closed).total_seconds() <= days * 86400:
            count += 1
    return count

def _scale(values: list) -> list:
    top = max(values, default=0)
    return [v / top if top > 0 else 0.0 for v in values]

def workload_penalty(open_issue_count: int, capacity: int = 3) -> float:
    """Returns a penalty value. 0 if under capacity, scales up beyond capacity."""
    return min(open_issue_count / max(capacity, 1), 1.0)

# --- Main scoring function ---

class ScoringEngine:
    def __init__(self):
        self.weights = load_weights()
        self._vectorizers = {}  # repo -> fitted TfidfVectorizer

    def fit(self, repo: str, profiles: list):
        """Pre-fit TF-IDF on all developer corpora for faster scoring."""
        texts = [p.get("resolved_text", "").strip() for p in profiles]
        texts = [text for text in texts if text]
        if not texts:
            self._vectorizers.pop(repo, None)
            return
        vec = TfidfVectorizer(max_features=5000, stop_words="english")
        try:
            vec.fit(texts)
        except ValueError:
            self._vectorizers.pop(repo, None)
            return
        self._vectorizers[repo] = vec

    def score(self, issue: dict, profile: dict) -> dict:
        """
        Returns a dict of individual signal values and the combined score.
        issue: output of core.issue_extractor.extract()
        profile: dict from developer_profiles table
        """
        w = self.weights
        vec = self._vectorizers.get(issue.get("repo"))

        # Domain-aware signals from the AI layer (Step 6). Both sides are
        # optional: no classification or no cached profile domains -> s7 = 0.
        classification = issue.get("classification") or {}
        issue_domains = classification.get("domains") or []
        try:
            dev_domains = domains_to_weights(json.loads(profile.get("domains_json") or "[]"))
        except Exception:
            dev_domains = {}

        # Parse profile JSON fields
        dev_files = json.loads(profile.get("files_json") or "{}")
        dev_components = json.loads(profile.get("components_json") or "{}")
        try:
            past_issue_list = json.loads(profile.get("resolved_issues_json") or "[]")
        except Exception:
            past_issue_list = []
        # Backward compat: if no individual issues stored, use the concatenated corpus as a single entry
        if not past_issue_list and profile.get("resolved_text", "").strip():
            past_issue_list = [profile["resolved_text"]]

        s1 = text_similarity(
            issue["text"],
            profile.get("resolved_text", ""),
            vectorizer=vec
        )
        s2 = past_issue_similarity(issue["text"], past_issue_list)
        s3 = component_overlap(issue.get("components", []), dev_components)
        s4 = file_affinity(issue.get("mentioned_files", []), dev_files)
        s5 = recency_score(
            profile.get("last_active", ""),
            reference_time=issue.get("evaluation_as_of"),
        )
        s6 = workload_penalty(
            profile.get("open_issue_count", 0),
            capacity=w.get("capacity_limit", 3)
        )
        s7 = domain_match(issue_domains, dev_domains)

        combined = (
            w["w1_text_similarity"]       * s1 +
            w["w2_past_issue_similarity"] * s2 +
            w["w3_component_overlap"]     * s3 +
            w["w4_file_affinity"]         * s4 +
            w["w5_recency"]               * s5 -
            w["w6_workload_penalty"]      * s6 +
            w.get("w7_domain_match", 0.0) * s7
        )

        return {
            "developer":    profile["username"],
            "final_score":  round(float(combined), 4),
            "s1_text":      round(s1, 4),
            "s2_past":      round(s2, 4),
            "s3_component": round(s3, 4),
            "s4_file":      round(s4, 4),
            "s5_recency":   round(s5, 4),
            "s6_workload":  round(s6, 4),
            "s7_domain":    round(s7, 4),
        }

    def _neighbor_votes(self, issue: dict, profiles: list) -> tuple:
        """Similarity votes of the most similar resolved issues, per developer."""
        texts, owners = {}, {}
        for p in profiles:
            items = json.loads(p.get("resolved_issues_json") or "[]")
            evidence = json.loads(p.get("evidence_json") or "[]")
            for i, text in enumerate(items):
                # Key by issue number so an issue fixed by two people is one neighbour.
                key = evidence[i].get("issue_num", text) if i < len(evidence) else text
                texts[key] = text
                owners.setdefault(key, set()).add(p["username"])
        votes, hits = {}, {}
        vec = self._vectorizers.get(issue.get("repo"))
        if not texts or vec is None:
            return votes, hits
        keys = list(texts)
        sims = cosine_similarity(vec.transform([issue["text"]]), vec.transform([texts[k] for k in keys]))[0]
        for j in np.argsort(-sims, kind="stable")[:NEIGHBORS]:
            if sims[j] <= 0:
                break
            for dev in owners[keys[j]]:
                votes[dev] = votes.get(dev, 0.0) + float(sims[j])
                hits[dev] = hits.get(dev, 0) + 1
        return votes, hits

    def _rank_revised(self, issue: dict, profiles: list) -> list:
        """GitAssign-R: linear score with activity, neighbour and repaired file signals."""
        w = {**DEFAULT_REVISED_WEIGHTS, **(self.weights.get("revised") or {})}
        as_of = issue.get("evaluation_as_of")
        votes, hits = self._neighbor_votes(issue, profiles)
        vec = self._vectorizers.get(issue.get("repo"))
        neighbors = _scale([votes.get(p["username"], 0.0) for p in profiles])
        files = _scale([basename_changes(issue.get("mentioned_files", []), json.loads(p.get("files_json") or "{}"))
                        for p in profiles])
        recent_counts = [resolved_within(p, 90, as_of) for p in profiles]
        active = _scale([math.log1p(n) for n in recent_counts])
        history = _scale([math.log1p(p.get("resolved_count") or 0) for p in profiles])
        issue_domains = (issue.get("classification") or {}).get("domains") or []
        out = []
        for j, p in enumerate(profiles):
            s1 = text_similarity(issue["text"], p.get("resolved_text") or "", vectorizer=vec)
            s3 = component_overlap(issue.get("components", []), json.loads(p.get("components_json") or "{}"))
            s5 = recency_score(p.get("last_active", ""), reference_time=as_of)
            s6 = workload_penalty(p.get("open_issue_count") or 0, self.weights.get("capacity_limit", 3))
            try:
                s7 = domain_match(issue_domains, domains_to_weights(json.loads(p.get("domains_json") or "[]")))
            except Exception:
                s7 = 0.0
            total = (w["text"] * s1 + w["neighbors"] * neighbors[j] + w["component"] * s3 + w["file"] * files[j]
                     + w["recency"] * s5 - w["workload"] * s6 + w["active_90d"] * active[j]
                     + w["history"] * history[j] + w["domain"] * s7)
            out.append({
                "developer": p["username"], "final_score": round(float(total), 4),
                "s1_text": round(s1, 4), "s2_past": round(neighbors[j], 4), "s3_component": round(s3, 4),
                "s4_file": round(files[j], 4), "s5_recency": round(s5, 4), "s6_workload": round(s6, 4),
                "s7_domain": round(s7, 4), "s8_active_90d": round(active[j], 4), "s9_history": round(history[j], 4),
                "neighbor_hits": hits.get(p["username"], 0), "resolved_90d": recent_counts[j],
            })
        return out

    def rank(self, issue: dict, profiles: list) -> list:
        """Return profiles ranked by score, best first."""
        if self.weights.get("ranker") == "gitassign-r":
            scored = self._rank_revised(issue, profiles)
            return sorted(scored, key=lambda x: (-x["final_score"], x["developer"].casefold()))
        scored = [self.score(issue, p) for p in profiles]
        return sorted(scored, key=lambda x: (-x["final_score"], x["developer"].casefold()))

# Singleton
_engine = None

def get_engine() -> ScoringEngine:
    global _engine
    if _engine is None:
        _engine = ScoringEngine()
    return _engine
