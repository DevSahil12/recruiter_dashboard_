# PlaceMux — Metric Dictionary (Recruiter Dashboards)

Every number on the dashboard must be explainable on the spot. This is the
source of truth for "where does this come from" — one row per metric.

| Metric | Source table(s) | Computed as | Decision it informs |
|---|---|---|---|
| Total onboarded | `students` | `COUNT(*)` per college | Did bulk onboarding actually land rows before telling recruiters the college is live? |
| Profile complete % | `students` | `SUM(profile_complete)/COUNT(*)` | Are students actually visible/discoverable to recruiters, or just rows in a table? |
| Consent opted-out | `students.consent_flag` | `COUNT(consent_flag=0)` | DPDP compliance — these students must never appear in recruiter-facing views |
| Onboarding trend | `students.onboarded_at` | daily count, last 30 days | Is onboarding a live ongoing process or did the pipe die? |
| Applied / Shortlisted / Interview / Offer | `applications.status` | funnel counts per college | Where is the funnel leaking — sourcing, screening, or closing? |
| Shortlist / Interview / Offer rate % | `applications` | stage count ÷ applied count | Which stage needs intervention this week |
| Time-to-shortlist (median hrs) | `application_status_log` | median(shortlisted_at − applied_at) | Are colleges/recruiters responding fast enough to keep students engaged? |
| Offers made / accepted | `placements` | `COUNT(*)`, `SUM(accepted)` | Is this season on track — the first number a founder asks for |
| Acceptance rate % | `placements` | `accepted ÷ offers` | Are our offers competitive, or are students taking other offers? |
| Avg CTC | `placements.ctc_lpa` | `AVG(ctc_lpa)` | Is this college attracting well-paying roles? |
| Upstream dependency status | `placements` (fed by Marketplace + outcome data) | row count + max(decided_at) age | Is the upstream feed this task depends on actually delivering, or are we building on a stale/empty pipe? |
| Recruiter engagement table | `recruiters` + `jobs` + `job_college` + `applications` | jobs posted & applications received per recruiter, per college | Which recruiter relationships are active for THIS college, not just registered globally |
| Recent events feed | `events` (raw log) | last N rows, this college only | The literal "is data really flowing" proof — raw rows, not an aggregate |
| Freshness status | `events.created_at` per college | age of most recent event; >48h = stale | Catches a "defined but not flowing" pipe before the founder does |
| Missing phone / incomplete profile / missing email % | `students` | null / flag rate per college | Surfaces real bulk-CSV messiness instead of hiding it |
| Duplicate student rows | `students.email` | `GROUP BY email HAVING COUNT(*)>1`, per college | Bulk CSV re-upload artifact — must be cleaned before recruiters see it |
| Spike check | `events`, by `event_type` | day's count vs 7-day rolling average | Sanity check — a metric that's "off" but unexplained destroys trust |
| Isolation proof | `students`, `applications` | cross-college row leakage count (should always be 0) | Direct answer to "can one college see another's data? prove it" |
| Benchmark by tier | `colleges`+`students`+`applications`+`placements` | aggregate-only, grouped by tier, no student-level rows | Cross-college comparison WITHOUT exposing any single college's raw data |

## Notes on scope

- Every per-college query in `metrics.py` and the isolation check filters by
  `college_id`. There is no query path in this app that returns another
  college's raw student/application rows.
- The only cross-college view (`benchmark_across_colleges`) is aggregated by
  **tier**, never by individual college name, and contains no student-level
  fields.
- Consent-opted-out students (`consent_flag = 0`) are counted but their
  identity is never surfaced in the recruiter-facing tables.
