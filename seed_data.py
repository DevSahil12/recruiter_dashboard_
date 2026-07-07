"""
PlaceMux — Seed data generator

This intentionally does NOT produce a clean happy-path dataset. It seeds:
  - multiple colleges at different scales (so cross-tenant leakage would be
    obvious if it happened)
  - a bulk CSV onboarding batch with realistic messiness (duplicate emails,
    missing phone numbers, incomplete profiles)
  - a full application funnel with real timestamped status transitions
  - one college with a STALE event feed (to prove freshness checks work)
  - a recent burst of events so "is data really flowing" has something true
    to point at right now, not just historically

Run: python3 seed_data.py
"""

import random
from datetime import datetime, timedelta
from database import connection, init_schema, DB_PATH

random.seed(42)
NOW = datetime.utcnow()


def ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


COLLEGES = [
    ("Shivalik Institute of Technology", "Chandigarh", "Tier-2"),
    ("Himgiri Engineering College", "Shimla", "Tier-3"),
    ("National Capital University", "Delhi", "Tier-1"),
    ("Deccan College of Engineering", "Hyderabad", "Tier-1"),
    ("Konkan Coastal Institute", "Pune", "Tier-2"),
]

COMPANIES = [
    ("Northbridge Analytics", "Data & AI"),
    ("Veltrix Systems", "Software"),
    ("Amber Retail Group", "Retail"),
    ("Corewave Finance", "FinTech"),
    ("Solstice Manufacturing", "Manufacturing"),
    ("Pinnacle Consulting", "Consulting"),
]

PROGRAMS = ["B.Tech CSE", "B.Tech ECE", "B.Tech Mech", "MBA", "M.Tech CSE", "BCA"]
FIRST = ["Aarav","Vihaan","Ishaan","Kabir","Reyansh","Ananya","Diya","Myra","Sara","Riya",
         "Rohan","Karan","Neha","Priya","Aditya","Sanya","Zoya","Arjun","Meera","Tanvi"]
LAST = ["Sharma","Verma","Gupta","Rao","Iyer","Nair","Chauhan","Bhat","Kapoor","Menon"]


def rand_name():
    return f"{random.choice(FIRST)} {random.choice(LAST)}"


def build():
    init_schema()
    with connection() as conn:
        cur = conn.cursor()

        # --- Colleges ---
        college_ids = []
        for i, (name, city, tier) in enumerate(COLLEGES, start=1):
            onboarded = NOW - timedelta(days=random.randint(30, 120))
            cur.execute(
                "INSERT INTO colleges (college_id, name, city, tier, onboarded_at) VALUES (?,?,?,?,?)",
                (i, name, city, tier, ts(onboarded)),
            )
            college_ids.append(i)

        # --- Recruiters & jobs ---
        recruiter_ids = []
        for i, (company, industry) in enumerate(COMPANIES, start=1):
            joined = NOW - timedelta(days=random.randint(20, 100))
            cur.execute(
                "INSERT INTO recruiters (recruiter_id, company, industry, joined_at) VALUES (?,?,?,?)",
                (i, company, industry, ts(joined)),
            )
            recruiter_ids.append(i)

        job_id = 1
        jobs_by_college = {c: [] for c in college_ids}
        for rid in recruiter_ids:
            n_jobs = random.randint(2, 4)
            for _ in range(n_jobs):
                posted = NOW - timedelta(days=random.randint(5, 60))
                ctc = round(random.uniform(4, 22), 1)
                cur.execute(
                    "INSERT INTO jobs (job_id, recruiter_id, title, ctc_lpa, posted_at) VALUES (?,?,?,?,?)",
                    (job_id, rid, f"Analyst/Engineer Role {job_id}", ctc, ts(posted)),
                )
                targeted = random.sample(college_ids, k=random.randint(2, len(college_ids)))
                for cid in targeted:
                    cur.execute("INSERT INTO job_college (job_id, college_id) VALUES (?,?)", (job_id, cid))
                    jobs_by_college[cid].append(job_id)
                job_id += 1

        # --- Students: bulk onboarding per college, with real messiness ---
        student_id = 1
        students_by_college = {c: [] for c in college_ids}
        used_emails = set()
        college_sizes = {1: 420, 2: 180, 3: 950, 4: 760, 5: 300}  # different scales on purpose

        for cid in college_ids:
            n = college_sizes[cid]
            batch_time = NOW - timedelta(days=random.randint(10, 45))
            for _ in range(n):
                name = rand_name()
                # ~4% duplicate email on purpose (bulk CSV re-upload artifact)
                if used_emails and random.random() < 0.04:
                    email = random.choice(list(used_emails))
                else:
                    email = f"{name.split()[0].lower()}.{student_id}@student.example"
                    used_emails.add(email)
                # ~7% missing phone (incomplete bulk row)
                phone = None if random.random() < 0.07 else f"9{random.randint(100000000,999999999)}"
                program = random.choice(PROGRAMS)
                grad_year = random.choice([2025, 2026, 2027])
                # profile_complete depends on having phone + being onboarded a few days ago
                profile_complete = 1 if (phone and random.random() < 0.82) else 0
                consent = 0 if random.random() < 0.02 else 1  # 2% opted out, must be respected
                jitter = timedelta(hours=random.randint(0, 240), minutes=random.randint(0, 59))
                onboarded_at = batch_time + jitter
                cur.execute(
                    """INSERT INTO students
                       (student_id, college_id, name, email, phone, program, graduation_year,
                        profile_complete, consent_flag, source, onboarded_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (student_id, cid, name, email, phone, program, grad_year,
                     profile_complete, consent, "bulk_csv", ts(onboarded_at)),
                )
                cur.execute(
                    "INSERT INTO events (event_type, college_id, student_id, payload, created_at) VALUES (?,?,?,?,?)",
                    ("student_onboarded", cid, student_id, f'{{"source":"bulk_csv"}}', ts(onboarded_at)),
                )
                students_by_college[cid].append(student_id)
                student_id += 1

        # --- Applications + status log + placements ---
        app_id = 1
        log_id = 1
        placement_id = 1
        for cid in college_ids:
            eligible_students = [s for s in students_by_college[cid]]
            jobs_here = jobs_by_college[cid] or [1]
            n_apps = int(len(eligible_students) * random.uniform(0.35, 0.65))
            applicants = random.sample(eligible_students, k=min(n_apps, len(eligible_students)))

            for sid in applicants:
                jid = random.choice(jobs_here)
                applied_at = NOW - timedelta(days=random.randint(1, 40), hours=random.randint(0, 23))
                cur.execute(
                    "INSERT INTO events (event_type, college_id, student_id, payload, created_at) VALUES (?,?,?,?,?)",
                    ("application_submitted", cid, sid, f'{{"job_id":{jid}}}', ts(applied_at)),
                )

                # funnel progression with realistic drop-off rates
                status = "applied"
                last_time = applied_at
                r = random.random()
                if r < 0.55:
                    final_status, stages = "rejected", [("rejected", 2)]
                elif r < 0.78:
                    final_status, stages = "shortlisted", [("shortlisted", 3)]
                elif r < 0.92:
                    final_status, stages = "interview", [("shortlisted", 2), ("interview", 4)]
                else:
                    final_status, stages = "offer", [("shortlisted", 2), ("interview", 4), ("offer", 3)]

                cur.execute(
                    """INSERT INTO applications
                       (application_id, student_id, job_id, college_id, status, applied_at, last_status_at)
                       VALUES (?,?,?,?,?,?,?)""",
                    (app_id, sid, jid, cid, "applied", ts(applied_at), ts(applied_at)),
                )
                cur.execute(
                    "INSERT INTO application_status_log (log_id, application_id, status, changed_at) VALUES (?,?,?,?)",
                    (log_id, app_id, "applied", ts(applied_at)),
                )
                log_id += 1

                for stg_status, days_later in stages:
                    last_time = last_time + timedelta(days=days_later, hours=random.randint(0, 12))
                    if last_time > NOW:
                        last_time = NOW - timedelta(hours=random.randint(1, 5))
                    cur.execute(
                        "INSERT INTO application_status_log (log_id, application_id, status, changed_at) VALUES (?,?,?,?)",
                        (log_id, app_id, stg_status, ts(last_time)),
                    )
                    cur.execute(
                        "INSERT INTO events (event_type, college_id, student_id, payload, created_at) VALUES (?,?,?,?,?)",
                        ("status_changed", cid, sid, f'{{"application_id":{app_id},"status":"{stg_status}"}}', ts(last_time)),
                    )
                    log_id += 1

                cur.execute("UPDATE applications SET status=?, last_status_at=? WHERE application_id=?",
                            (final_status, ts(last_time), app_id))

                if final_status == "offer":
                    accepted = 1 if random.random() < 0.7 else 0
                    ctc = round(random.uniform(4, 22), 1)
                    cur.execute(
                        """INSERT INTO placements
                           (placement_id, application_id, student_id, college_id, ctc_lpa, accepted, decided_at)
                           VALUES (?,?,?,?,?,?,?)""",
                        (placement_id, app_id, sid, cid, ctc, accepted, ts(last_time)),
                    )
                    cur.execute(
                        "INSERT INTO events (event_type, college_id, student_id, payload, created_at) VALUES (?,?,?,?,?)",
                        ("placement_recorded", cid, sid, f'{{"accepted":{accepted}}}', ts(last_time)),
                    )
                    placement_id += 1

                app_id += 1

        # --- Recruiter login / dashboard_viewed events (engagement signal) ---
        for rid in recruiter_ids:
            for _ in range(random.randint(5, 20)):
                t = NOW - timedelta(days=random.randint(0, 30), hours=random.randint(0, 23))
                cur.execute(
                    "INSERT INTO events (event_type, recruiter_id, payload, created_at) VALUES (?,?,?,?)",
                    ("recruiter_login", rid, "{}", ts(t)),
                )

        # --- Freshness test: make college_id=2 (Himgiri) deliberately STALE ---
        # its most recent event will be ~9 days old, everyone else recent (<12h)
        # this is what the freshness check in data_quality.py should catch.
        cur.execute("DELETE FROM events WHERE college_id=2 AND created_at > ?",
                    (ts(NOW - timedelta(days=9)),))

        # --- Fresh burst in last 6 hours for the other colleges, so "data is
        # really flowing right now" is demonstrably true, not just historical ---
        for cid in college_ids:
            if cid == 2:
                continue
            for _ in range(random.randint(8, 25)):
                t = NOW - timedelta(minutes=random.randint(1, 360))
                sid = random.choice(students_by_college[cid])
                cur.execute(
                    "INSERT INTO events (event_type, college_id, student_id, payload, created_at) VALUES (?,?,?,?,?)",
                    ("dashboard_viewed", cid, sid, "{}", ts(t)),
                )

        conn.commit()
    print(f"Seeded database at {DB_PATH}")


if __name__ == "__main__":
    if DB_PATH.exists():
        DB_PATH.unlink()
    build()
