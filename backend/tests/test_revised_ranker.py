"""GitAssign-R ranker: file matching, neighbour votes, activity, bots, config."""
import json
from app.core.explanation_engine import explain
from app.core.issue_extractor import extract
from app.core.profile_builder import is_bot
from app.core.scoring_engine import ScoringEngine, basename_changes, resolved_within

NOW = "2026-06-01T00:00:00Z"


def profile(name, texts=(), closed="2026-05-20T00:00:00Z", files=None, numbers=None, last="2026-05-25T00:00:00Z"):
    numbers = numbers or range(1, len(texts) + 1)
    return {
        "username": name, "resolved_text": " ".join(texts), "resolved_issues_json": json.dumps(list(texts)),
        "evidence_json": json.dumps([{"issue_num": n, "closed_at": closed} for n in numbers]),
        "files_json": json.dumps(files or {}), "components_json": "{}", "last_active": last,
        "open_issue_count": 0, "resolved_count": len(texts),
    }


def engine(profiles):
    e = ScoringEngine()
    e.weights["ranker"] = "gitassign-r"
    e.fit("r", profiles)
    return e


def issue(title="parser crash", body=""):
    out = extract({"repo": "r", "number": 9, "title": title, "body": body, "labels": "[]"})
    out["evaluation_as_of"] = NOW
    return out


def test_shipped_config_uses_revised_ranker():
    assert ScoringEngine().weights["ranker"] == "gitassign-r"


def test_mixed_case_file_names_match():
    mentioned = issue(body="fails in src/core/Parser.java")["mentioned_files"]
    assert basename_changes(mentioned, {"src/core/Parser.java": 3}) > 0
    assert basename_changes(mentioned, {"src/core/Lexer.java": 3}) == 0


def test_recent_window_ignores_old_and_future():
    assert resolved_within(profile("a", ["x"]), 90, NOW) == 1
    assert resolved_within(profile("a", ["x"], closed="2025-01-01T00:00:00Z"), 90, NOW) == 0
    assert resolved_within(profile("a", ["x"], closed="2026-07-01T00:00:00Z"), 90, NOW) == 0


def test_active_developer_outranks_dormant_one():
    ps = [profile("dormant", ["parser crash"], closed="2023-01-01T00:00:00Z", last="2023-01-01T00:00:00Z", numbers=[1]),
          profile("zactive", ["parser crash", "lexer bug"], numbers=[2, 3])]
    assert engine(ps).rank(issue(), ps)[0]["developer"] == "zactive"


def test_shared_issue_is_one_neighbour_for_both_developers():
    ps = [profile("a", ["parser crash"], numbers=[1]), profile("b", ["parser crash"], numbers=[1])]
    ranked = engine(ps).rank(issue(), ps)
    assert [r["neighbor_hits"] for r in ranked] == [1, 1]


def test_empty_profiles_are_safe():
    ps = [profile("a")]
    assert engine(ps).rank(issue(), ps)[0]["s2_past"] == 0.0
    assert engine([]).rank(issue(), []) == []


def test_explanation_lists_new_signals():
    ps = [profile("a", ["parser crash"])]
    i = issue()
    result = explain(i, ps[0], engine(ps).rank(i, ps)[0])
    assert "1 issue(s)" in result["signals"]["recent_activity"]["label"]
    assert "history" in result["signals"]


def test_bots_are_recognised():
    assert is_bot("dependabot[bot]") and is_bot("release-bot")
    assert not is_bot("abbott") and not is_bot("talbot")
