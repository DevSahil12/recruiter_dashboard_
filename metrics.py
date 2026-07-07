"""
PlaceMux — Metrics layer

Rule for this whole file: every function takes college_id and returns ONLY
that college's numbers, computed straight off events/applications/placements.
Nothing here is hard-coded or mocked — if the underlying tables are empty,
these return honestly empty/zero results, not fabricated numbers.

Each function's docstring is also its entry in metric_dictionary.md — the
"where does this number come from" answer a recruiter/placement officer
should be able to get on the spot (see study guide Section 4: Sourcing & trust).
"""

import pandas as pd
from datetime import datetime, timedelta
from database import connection


def _df(query, params=()):
    with connection() as conn:
        return pd.read_sql_query(query, conn, params=params)


# ---------------------------------------------------------------------------
# 1. Onboarding metrics
# ---------------------------------------------------------------------------

def students_onboarded(college_id: int) -> dict:
    """Source: students table, filtered by college_id, source='bulk_csv'.
    Decision this informs: whether bulk onboarding actually landed real rows
    before recruiters are told the college is 'live'."""
    df = _df(
        "SELECT COUNT(*) AS total, SUM(profile_complete) AS complete, "
        "SUM(CASE WHEN consent_flag=0 THEN 1 ELSE 0 END) AS opted_out "
        "FROM students WHERE college_id=?", (college_id,)
    )
    row = df.iloc[0]
    total = int(row["total"] or 0)
    complete = int(row["complete"] or 0)
    return {
        "total_onboarded": total,
        "profile_complete": complete,
        "profile_complete_pct": round(100 * complete / total, 1) if total else 0.0,
        "consent_opted_out": int(row["opted_out"] or 0),
    }


def onboarding_trend(college_id: int, days: int = 30) -> pd.DataFrame:
    """Source: students.onboarded_at grouped by day. Decision: is bulk
    onboarding still an ongoing/live process or did it stop (dead pipe)?"""
    since = (datetime.utcnow() - timedelta(days=days)).strftime("%Y-%m-%d")
    return _df(
        "SELECT date(onboarded_at) AS day, COUNT(*) AS students "
        "FROM students WHERE college_id=? AND date(onboarded_at) >= ? "
        "GROUP BY day ORDER BY day", (college_id, since)
    )


# ---------------------------------------------------------------------------
# 2. Recruiter funnel metrics
# ---------------------------------------------------------------------------

def funnel_counts(college_id: int) -> dict:
    """Source: applications table current status, filtered by college_id.
    Decision: where is the funnel leaking — is it sourcing (applied count),
    screening (shortlist rate), or closing (offer->accept rate)?"""
    df = _df(
        "SELECT status, COUNT(*) AS n FROM applications WHERE college_id=? GROUP BY status",
        (college_id,)
    )
    counts = {row["status"]: int(row["n"]) for _, row in df.iterrows()}
    applied_total = sum(counts.values())
    shortlisted = counts.get("shortlisted", 0) + counts.get("interview", 0) + counts.get("offer", 0)
    interview = counts.get("interview", 0) + counts.get("offer", 0)
    offer = counts.get("offer", 0)
    return {
        "applied": applied_total,
        "shortlisted": shortlisted,
        "interview": interview,
        "offer": offer,
        "rejected": counts.get("rejected", 0),
        "shortlist_rate_pct": round(100 * shortlisted / applied_total, 1) if applied_total else 0.0,
        "interview_rate_pct": round(100 * interview / applied_total, 1) if applied_total else 0.0,
        "offer_rate_pct": round(100 * offer / applied_total, 1) if applied_total else 0.0,
    }


def time_to_shortlist_hours(college_id: int) -> float | None:
    """Source: application_status_log — first 'applied' timestamp vs first
    'shortlisted' timestamp per application, median across the college.
    Decision: are recruiters/colleges responding fast enough to keep students
    engaged, or is the funnel too slow (students drop out / take other offers)?"""
    df = _df(
        """
        WITH applied AS (
          SELECT application_id, MIN(changed_at) AS applied_at
          FROM application_status_log WHERE status='applied' GROUP BY application_id
        ), shortlisted AS (
          SELECT application_id, MIN(changed_at) AS shortlisted_at
          FROM application_status_log WHERE status='shortlisted' GROUP BY application_id
        )
        SELECT a.application_id, a.applied_at AS applied_at, s.shortlisted_at AS shortlisted_at
        FROM applied a JOIN shortlisted s ON a.application_id = s.application_id
        JOIN applications ap ON ap.application_id = a.application_id
        WHERE ap.college_id = ?
        """, (college_id,)
    )
    if df.empty:
        return None
    df["applied_at"] = pd.to_datetime(df["applied_at"])
    df["shortlisted_at"] = pd.to_datetime(df["shortlisted_at"])
    hours = (df["shortlisted_at"] - df["applied_at"]).dt.total_seconds() / 3600
    return round(float(hours.median()), 1)


# ---------------------------------------------------------------------------
# 3. Placement / outcome metrics (depends on the upstream "Marketplace +
#    outcome data" dependency called out in the study guide — Section 3/10)
# ---------------------------------------------------------------------------

def placement_summary(college_id: int) -> dict:
    """Source: placements table (upstream dependency: marketplace outcome
    feed). Decision: is this college's placement season on track — the
    number a founder/placement officer would actually ask for first."""
    df = _df(
        "SELECT COUNT(*) AS offers, SUM(accepted) AS accepted, AVG(ctc_lpa) AS avg_ctc "
        "FROM placements WHERE college_id=?", (college_id,)
    )
    row = df.iloc[0]
    offers = int(row["offers"] or 0)
    accepted = int(row["accepted"] or 0)
    return {
        "offers_made": offers,
        "offers_accepted": accepted,
        "acceptance_rate_pct": round(100 * accepted / offers, 1) if offers else 0.0,
        "avg_ctc_lpa": round(float(row["avg_ctc"]), 2) if row["avg_ctc"] else 0.0,
    }


def upstream_dependency_status() -> dict:
    """Checks whether the 'Marketplace + outcome data' upstream dependency
    (study guide Section 3 & 10) is actually delivering rows, and how
    recently. This is the honest 'is our dependency actually ready' check —
    not an assumption."""
    df = _df("SELECT COUNT(*) AS n, MAX(decided_at) AS latest FROM placements")
    row = df.iloc[0]
    n = int(row["n"] or 0)
    latest = row["latest"]
    stale = True
    if latest:
        age_days = (datetime.utcnow() - pd.to_datetime(latest)).total_seconds() / 86400
        stale = age_days > 14
    return {"placement_rows": n, "latest_outcome_at": latest, "dependency_stale": stale}


# ---------------------------------------------------------------------------
# 4. Recruiter engagement
# ---------------------------------------------------------------------------

def recruiter_engagement(college_id: int) -> pd.DataFrame:
    """Source: jobs targeting this college joined to recruiters, plus
    application counts per recruiter. Decision: which recruiter relationships
    are actually active for THIS college vs just registered."""
    return _df(
        """
        SELECT r.company, r.industry, COUNT(DISTINCT j.job_id) AS jobs_posted,
               COUNT(a.application_id) AS applications_received
        FROM job_college jc
        JOIN jobs j ON j.job_id = jc.job_id
        JOIN recruiters r ON r.recruiter_id = j.recruiter_id
        LEFT JOIN applications a ON a.job_id = j.job_id AND a.college_id = jc.college_id
        WHERE jc.college_id = ?
        GROUP BY r.recruiter_id
        ORDER BY applications_received DESC
        """, (college_id,)
    )


def recent_events(college_id: int, limit: int = 15) -> pd.DataFrame:
    """Source: raw events table, this college only, most recent first. This is
    the literal 'is data really flowing' proof — raw rows, not an aggregate."""
    return _df(
        "SELECT event_type, student_id, payload, created_at FROM events "
        "WHERE college_id=? ORDER BY created_at DESC LIMIT ?",
        (college_id, limit)
    )


def college_list() -> pd.DataFrame:
    return _df("SELECT college_id, name, city, tier FROM colleges ORDER BY name")


def benchmark_across_colleges() -> pd.DataFrame:
    """Anonymized, aggregate-only cross-college view (no student-level data,
    no names) — used ONLY to answer 'how do we compare', never to expose one
    college's raw records to another. See isolation test in data_quality.py."""
    return _df(
        """
        SELECT c.tier,
               COUNT(DISTINCT s.student_id) AS students,
               COUNT(DISTINCT a.application_id) AS applications,
               COUNT(DISTINCT p.placement_id) AS placements
        FROM colleges c
        LEFT JOIN students s ON s.college_id = c.college_id
        LEFT JOIN applications a ON a.college_id = c.college_id
        LEFT JOIN placements p ON p.college_id = c.college_id
        GROUP BY c.tier
        """
    )
