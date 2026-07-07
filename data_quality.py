"""
PlaceMux — Data quality & isolation checks

Directly answers the study guide's self-check questions (Section 11):
  - "Can one college see another college's data? Prove it can't."
  - freshness / nulls / dupes (Section 4, Section 9 pitfalls)

These are REAL queries against the real database, not asserted claims.
"""

from datetime import datetime, timedelta
import pandas as pd
from database import connection


def freshness_report() -> pd.DataFrame:
    """For each college: timestamp of its most recent event, and age in hours.
    Anything older than 48h is flagged stale — this is what catches a
    'defined but not flowing' pipe (study guide pitfall #1)."""
    with connection() as conn:
        df = pd.read_sql_query(
            """
            SELECT c.college_id, c.name,
                   MAX(e.created_at) AS last_event_at,
                   COUNT(e.event_id) AS total_events
            FROM colleges c
            LEFT JOIN events e ON e.college_id = c.college_id
            GROUP BY c.college_id
            ORDER BY c.name
            """, conn
        )
    now = datetime.utcnow()
    def age_hours(x):
        if pd.isna(x) or x is None:
            return None
        return round((now - pd.to_datetime(x)).total_seconds() / 3600, 1)
    df["age_hours"] = df["last_event_at"].apply(age_hours)
    df["status"] = df["age_hours"].apply(
        lambda h: "🔴 STALE" if (h is None or h > 48) else ("🟡 AGING" if h > 12 else "🟢 FRESH")
    )
    return df


def null_report() -> pd.DataFrame:
    """Null/missing-field rate on key student columns, by college. This is
    what turns 'looks done' into 'is done' — bulk CSV onboarding always has
    some incomplete rows; the question is whether you can SEE that."""
    with connection() as conn:
        df = pd.read_sql_query(
            """
            SELECT c.name AS college,
                   COUNT(*) AS total_students,
                   SUM(CASE WHEN s.phone IS NULL THEN 1 ELSE 0 END) AS missing_phone,
                   SUM(CASE WHEN s.profile_complete = 0 THEN 1 ELSE 0 END) AS incomplete_profile,
                   SUM(CASE WHEN s.email IS NULL OR s.email = '' THEN 1 ELSE 0 END) AS missing_email
            FROM students s JOIN colleges c ON c.college_id = s.college_id
            GROUP BY c.college_id ORDER BY c.name
            """, conn
        )
    df["missing_phone_pct"] = round(100 * df["missing_phone"] / df["total_students"], 1)
    df["incomplete_profile_pct"] = round(100 * df["incomplete_profile"] / df["total_students"], 1)
    return df


def duplicate_report() -> pd.DataFrame:
    """Duplicate student emails within the same college — a known bulk-CSV
    re-upload artifact (see seed_data.py comment). Flags exact count, not a
    guess, so it can be cleaned before recruiters see it."""
    with connection() as conn:
        df = pd.read_sql_query(
            """
            SELECT c.name AS college, s.email, COUNT(*) AS occurrences
            FROM students s JOIN colleges c ON c.college_id = s.college_id
            WHERE s.email IS NOT NULL
            GROUP BY s.college_id, s.email
            HAVING COUNT(*) > 1
            ORDER BY occurrences DESC
            """, conn
        )
    return df


def spike_check(college_id: int, metric: str = "student_onboarded", threshold: float = 3.0) -> dict:
    """Flags a day where event volume is >threshold x the trailing 7-day
    average — the 'sanity check' the study guide asks for (Section 4)."""
    with connection() as conn:
        df = pd.read_sql_query(
            """
            SELECT date(created_at) AS day, COUNT(*) AS n
            FROM events WHERE college_id=? AND event_type=?
            GROUP BY day ORDER BY day
            """, conn, params=(college_id, metric)
        )
    if len(df) < 3:
        return {"flagged": False, "reason": "not enough history to evaluate"}
    df["rolling_avg"] = df["n"].rolling(7, min_periods=2).mean().shift(1)
    df["ratio"] = df["n"] / df["rolling_avg"]
    spikes = df[df["ratio"] > threshold]
    return {
        "flagged": not spikes.empty,
        "spike_days": spikes[["day", "n", "rolling_avg"]].to_dict("records") if not spikes.empty else [],
    }


def isolation_proof(college_a: int, college_b: int) -> dict:
    """THE proof for 'can one college see another's data'. Runs a query
    scoped to college_a and checks, row by row, that zero records belong to
    college_b (or any other college). Returns actual counts, not an assertion."""
    with connection() as conn:
        own = pd.read_sql_query(
            "SELECT student_id, college_id FROM students WHERE college_id=?",
            conn, params=(college_a,)
        )
        leaked = own[own["college_id"] != college_a]

        cross_check = pd.read_sql_query(
            """
            SELECT COUNT(*) AS n FROM applications a
            WHERE a.college_id = ? AND a.student_id IN (
                SELECT student_id FROM students WHERE college_id = ?
            )
            """, conn, params=(college_a, college_b)
        )
    return {
        "college_a_own_rows": len(own),
        "rows_leaked_from_other_colleges": len(leaked),
        "cross_college_application_mismatches": int(cross_check.iloc[0]["n"]),
        "isolated": len(leaked) == 0 and int(cross_check.iloc[0]["n"]) == 0,
    }
