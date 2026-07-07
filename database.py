"""
PlaceMux — Database layer
Task 19 · Bulk Onboarding & Recruiter Views

Every table here maps to something in metric_dictionary.md so any number on the
dashboard can be traced back to (a) which table, (b) which column, (c) which event.
"""

import sqlite3
from pathlib import Path
from contextlib import contextmanager

DB_PATH = Path(__file__).parent / "placemux.db"

SCHEMA = """
-- Tenants: each row is one college. This is the isolation boundary for
-- everything downstream — every query in metrics.py is scoped by college_id.
CREATE TABLE IF NOT EXISTS colleges (
    college_id      INTEGER PRIMARY KEY,
    name            TEXT NOT NULL,
    city            TEXT,
    tier            TEXT CHECK(tier IN ('Tier-1','Tier-2','Tier-3')),
    onboarded_at    TEXT NOT NULL
);

-- Students, bulk-onboarded per college (source = 'bulk_csv' or 'manual').
-- consent_flag exists because DPDP requires we track whether the student
-- consented to recruiter visibility of their profile.
CREATE TABLE IF NOT EXISTS students (
    student_id      INTEGER PRIMARY KEY,
    college_id      INTEGER NOT NULL REFERENCES colleges(college_id),
    name            TEXT,
    email           TEXT,
    phone           TEXT,
    program         TEXT,
    graduation_year INTEGER,
    profile_complete INTEGER NOT NULL DEFAULT 0,
    consent_flag    INTEGER NOT NULL DEFAULT 1,
    source          TEXT CHECK(source IN ('bulk_csv','manual')),
    onboarded_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recruiters (
    recruiter_id    INTEGER PRIMARY KEY,
    company         TEXT NOT NULL,
    industry        TEXT,
    joined_at       TEXT NOT NULL
);

-- A job posting can target multiple colleges (job_college mapping).
CREATE TABLE IF NOT EXISTS jobs (
    job_id          INTEGER PRIMARY KEY,
    recruiter_id    INTEGER NOT NULL REFERENCES recruiters(recruiter_id),
    title           TEXT,
    ctc_lpa         REAL,
    posted_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_college (
    job_id          INTEGER NOT NULL REFERENCES jobs(job_id),
    college_id      INTEGER NOT NULL REFERENCES colleges(college_id),
    PRIMARY KEY (job_id, college_id)
);

-- The funnel. status_history captures each transition so we can compute
-- time-to-shortlist etc. from real event timestamps, not just the final state.
CREATE TABLE IF NOT EXISTS applications (
    application_id  INTEGER PRIMARY KEY,
    student_id      INTEGER NOT NULL REFERENCES students(student_id),
    job_id          INTEGER NOT NULL REFERENCES jobs(job_id),
    college_id      INTEGER NOT NULL REFERENCES colleges(college_id),
    status          TEXT CHECK(status IN
                      ('applied','shortlisted','interview','offer','rejected','withdrawn')),
    applied_at      TEXT NOT NULL,
    last_status_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS application_status_log (
    log_id          INTEGER PRIMARY KEY,
    application_id  INTEGER NOT NULL REFERENCES applications(application_id),
    status          TEXT NOT NULL,
    changed_at      TEXT NOT NULL
);

-- Outcomes: the "Marketplace + outcome data" this task explicitly depends on
-- (see study guide, Section 3 upstream dependency). If this table is empty
-- or stale, placement-rate metrics must degrade visibly, not silently.
CREATE TABLE IF NOT EXISTS placements (
    placement_id    INTEGER PRIMARY KEY,
    application_id  INTEGER NOT NULL REFERENCES applications(application_id),
    student_id      INTEGER NOT NULL REFERENCES students(student_id),
    college_id      INTEGER NOT NULL REFERENCES colleges(college_id),
    ctc_lpa         REAL,
    accepted         INTEGER NOT NULL DEFAULT 0,
    decided_at      TEXT NOT NULL
);

-- Raw analytics event log — the actual "events" everything else is derived
-- from. This is what Stage B.3 in the study guide ("validate data is really
-- flowing") checks against: is this table getting fresh rows or not.
CREATE TABLE IF NOT EXISTS events (
    event_id        INTEGER PRIMARY KEY,
    event_type       TEXT NOT NULL,
    college_id       INTEGER,
    recruiter_id     INTEGER,
    student_id       INTEGER,
    payload          TEXT,
    created_at       TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_students_college ON students(college_id);
CREATE INDEX IF NOT EXISTS idx_apps_college ON applications(college_id);
CREATE INDEX IF NOT EXISTS idx_placements_college ON placements(college_id);
CREATE INDEX IF NOT EXISTS idx_events_created ON events(created_at);
CREATE INDEX IF NOT EXISTS idx_events_college ON events(college_id);
"""


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def connection():
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_schema():
    with connection() as conn:
        conn.executescript(SCHEMA)


def db_exists_and_seeded() -> bool:
    if not DB_PATH.exists():
        return False
    try:
        with connection() as conn:
            n = conn.execute("SELECT COUNT(*) FROM students").fetchone()[0]
        return n > 0
    except sqlite3.OperationalError:
        return False
