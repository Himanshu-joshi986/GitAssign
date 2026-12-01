"""
Build and store per-developer expertise profiles from repository history.
"""
import json, re
from datetime import datetime, timezone
from app.db.init_db import get_conn


def _normalise_date(s: str) -> str:
    """
    Best-effort conversion of various date formats to an ISO 8601 string
    compatible with datetime.fromisoformat() (for recency_score).
    Handles:
      - "2001-10-18 11:51:14 -0400"  (bughub space-separated offset)
      - "2001-10-18T11:51:14"         (ISO w/o tz)
      - "2001-10-18T11:51:14Z"       (ISO Z)
      - "2001-10-18"                     (date only)
    Returns normalised ISO string or "" on failure.
    """
    if not s:
        return ""
    s = s.strip()

    # Already ISO compatible — try parse first
    for candidate in (s, s.replace("Z", "+00:00")):
        try:
            datetime.fromisoformat(candidate)
            return candidate
        except Exception:
            pass

    # "YYYY-MM-DD HH:MM:SS +NNNN" → replace " +" / " -" with "+" / "-" and pad offset
    m = re.match(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})\s*([+-]\d{2}):?(\d{2})?$", s)
    if m:
        date, time, sign, mins = m.groups()
        mins = mins if mins else "00"
        try:
            iso = f"{date}T{time}{sign}{mins[:2]}:{mins[-2:]}"
            datetime.fromisoformat(iso)
            return iso
        except Exception:
            pass

    # Same pattern but offset without colon: "+0400"
    m2 = re.match(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})\s*([+-]\d{2})(\d{2})$", s)
    if m2:
        date, time, sign_hh, mm = m2.groups()
        try:
            iso = f"{date}T{time}{sign_hh}:{mm}"
            datetime.fromisoformat(iso)
            return iso
        except Exception:
            pass

    # Date only
    m3 = re.match(r"^(\d{4}-\d{2}-\d{2})$", s)
    if m3:
        return s + "T00:00:00+00:00"

    # Last resort: strptime with common formats
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
    ):
        try:
            dt = datetime.strptime(s, fmt)
            return dt.replace(tzinfo=timezone.utc).isoformat()
        except Exception:
            continue

    return ""


# Newest resolved issues kept per developer (neighbour voting and activity counts).
MAX_HISTORY = 1000


def is_bot(username: str) -> bool:
    """Automation accounts must never be proposed as assignees."""
    return (username or "").lower().endswith(("[bot]", "-bot"))


def build_profiles(repo: str, cutoff_date: str = None, persist: bool = True):
    """
    Build profiles for all developers in a repo.
    cutoff_date: ISO string — only use data before this date (for replay evaluation).
    persist: write profiles to the live profile table. Historical replay profiles
        should set this to False so evaluation cannot overwrite live state.
    """
    conn = get_conn()

    # Candidate filter: only contributors with real previous history.
    # - repository_developers with at least one contribution
    # - developers who resolved at least one issue
    # - commit authors
    resolvers = conn.execute("""
        SELECT username FROM repository_developers
        WHERE repo=? AND contributions > 0
        UNION
        SELECT resolver FROM issue_pr_links WHERE repo=? AND resolver IS NOT NULL AND resolver != ''
        UNION
        SELECT author FROM commits WHERE repo=? AND author != ''
    """, (repo, repo, repo)).fetchall()

    profiles = {}
    for row in resolvers:
        dev = row["username"]
        if is_bot(dev):
            continue
        profile = _build_single(conn, repo, dev, cutoff_date)
        if profile:
            profiles[dev] = profile
            if persist:
                _save_profile(conn, repo, dev, profile)

    if persist:
        # Prune stale profiles: contributors who no longer qualify (no commits,
        # no resolved issues) must not keep polluting rankings forever.
        stale = conn.execute(
            "SELECT username FROM developer_profiles WHERE repo=?", (repo,)
        ).fetchall()
        kept = set(profiles)
        pruned = 0
        for row in stale:
            if row["username"] not in kept:
                conn.execute(
                    "DELETE FROM developer_profiles WHERE repo=? AND username=?",
                    (repo, row["username"]),
                )
                pruned += 1
        if pruned:
            print(f"[profiles] pruned {pruned} stale profiles for {repo}")
        conn.commit()
    conn.close()
    print(f"[profiles] built {len(profiles)} profiles for {repo}")
    return profiles

def _build_single(conn, repo: str, developer: str, cutoff_date: str = None) -> dict:
    """Build a single developer profile."""

    # Date filter clause
    date_params_issues = [repo, developer]
    date_params_commits = [repo, developer]
    if cutoff_date:
        date_filter_issues = " AND i.closed_at < ?"
        date_filter_commits = " AND created_at < ?"
        date_params_issues.append(cutoff_date)
        date_params_commits.append(cutoff_date)
    else:
        date_filter_issues = ""
        date_filter_commits = ""

    # Get resolved issues (exclude not_planned closures — they are not real history)
    resolved = conn.execute(f"""
        SELECT DISTINCT i.number, i.title, i.body, i.labels, i.closed_at
        FROM issues i
        JOIN issue_pr_links l ON l.repo=i.repo AND l.issue_num=i.number
        WHERE i.repo=? AND l.resolver=? AND i.state='closed'
          AND (i.state_reason IS NULL OR i.state_reason != 'not_planned')
          {date_filter_issues}
        ORDER BY i.closed_at DESC
    """, date_params_issues).fetchall()

    # Aggregate resolved issue text
    resolved_texts_list = []
    evidence = []
    for r in resolved:
        issue_text = f"{r['title'] or ''} {r['body'] or ''}"
        if issue_text.strip():
            resolved_texts_list.append(issue_text)
            evidence.append({
                "issue_num": r["number"],
                "title": r["title"] or "",
                "text": issue_text[:2000],
                "closed_at": r["closed_at"] or "",
            })

    resolved_text = " ".join(resolved_texts_list)[:50000]

    # Individual issue texts for past_issue_similarity signal
    resolved_issues_json = json.dumps(resolved_texts_list[:MAX_HISTORY])

    # Aggregate component/label counts
    components = {}
    for r in resolved:
        try:
            labels = json.loads(r["labels"] or "[]")
        except Exception:
            labels = []
        for l in labels:
            components[l.lower()] = components.get(l.lower(), 0) + 1

    # Get commits and file changes
    commits_data = conn.execute(f"""
        SELECT files_json, created_at FROM commits
        WHERE repo=? AND author=? {date_filter_commits}
        ORDER BY created_at DESC LIMIT 500
    """, date_params_commits).fetchall()

    # History filter: only keep profiles backed by at least one commit or one
    # resolved issue. Replay behaviour above (cutoff + no resolved → None) is
    # unchanged; this only stops empty live profiles for inactive contributors.
    if not resolved and not commits_data:
        return None

    files = {}
    last_active = None
    for c in commits_data:
        c_date_raw = c["created_at"] or ""
        c_date = _normalise_date(c_date_raw) if c_date_raw else ""
        if c_date and (last_active is None or c_date > last_active):
            last_active = c_date
        try:
            file_list = json.loads(c["files_json"] or "[]")
            for f in file_list:
                files[f] = files.get(f, 0) + 1
        except Exception:
            pass

    # Bughub / datasets without commits: fall back to latest resolved closed_at
    if not last_active:
        for r in resolved:
            closed_raw = (r["closed_at"] or "").strip()
            if not closed_raw:
                continue
            # Try to normalise bughub-style date (with space-separated timezone offset)
            # to ISO 8601 so recency_score can parse it.
            closed_iso = _normalise_date(closed_raw)
            if closed_iso and (last_active is None or closed_iso > last_active):
                last_active = closed_iso

    # Current open issue count
    open_count = 0
    if cutoff_date:
        open_issues = conn.execute(
            """
            SELECT assignees_json FROM issues
            WHERE repo=? AND created_at < ?
              AND (state='open' OR closed_at IS NULL OR closed_at >= ?)
            """,
            (repo, cutoff_date, cutoff_date),
        ).fetchall()
    else:
        open_issues = conn.execute(
            "SELECT assignees_json FROM issues WHERE repo=? AND state='open'", (repo,)
        ).fetchall()
    for issue in open_issues:
        try:
            if developer in json.loads(issue["assignees_json"] or "[]"):
                open_count += 1
        except Exception:
            pass

    return {
        "username":         developer,
        "repo":             repo,
        "files_json":       json.dumps(files),
        "components_json":  json.dumps(components),
        "resolved_text":    resolved_text,
        "resolved_issues_json": resolved_issues_json,
        "evidence_json": json.dumps(evidence[:MAX_HISTORY]),
        "profile_version": 1,
        "last_active":      last_active or "",
        "open_issue_count": open_count,
        "resolved_count":   len(resolved),
    }

def _save_profile(conn, repo: str, developer: str, profile: dict):
    conn.execute("""
        INSERT INTO developer_profiles
            (username, repo, files_json, components_json, resolved_text,
             resolved_issues_json, evidence_json, profile_version,
             last_active, open_issue_count, resolved_count, updated_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(username, repo) DO UPDATE SET
            files_json=excluded.files_json,
            components_json=excluded.components_json,
            resolved_text=excluded.resolved_text,
            resolved_issues_json=excluded.resolved_issues_json,
            evidence_json=excluded.evidence_json,
            profile_version=excluded.profile_version,
            last_active=excluded.last_active,
            open_issue_count=excluded.open_issue_count,
            resolved_count=excluded.resolved_count,
            updated_at=excluded.updated_at
    """, (
        developer, repo,
        profile["files_json"], profile["components_json"],
        profile["resolved_text"], profile["resolved_issues_json"],
        profile["evidence_json"], profile["profile_version"],
        profile["last_active"], profile["open_issue_count"], profile["resolved_count"],
        datetime.now(timezone.utc).isoformat()
    ))

def load_profiles(repo: str) -> list:
    """Load all stored profiles for a repo."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM developer_profiles WHERE repo=?", (repo,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]

def load_profile(repo: str, username: str) -> dict | None:
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM developer_profiles WHERE repo=? AND username=?",
        (repo, username)
    ).fetchone()
    conn.close()
    return dict(row) if row else None
