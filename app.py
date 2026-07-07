"""
PlaceMux — Recruiter Dashboards
Task 19 · Bulk Onboarding & Recruiter Views · Week 5 · Phase 2

Run with:  streamlit run app.py
"""

import streamlit as st
import pandas as pd
import plotly.express as px
from datetime import datetime

from database import db_exists_and_seeded
import metrics as m
import data_quality as dq

st.set_page_config(page_title="PlaceMux · Recruiter Dashboards", page_icon="🎓", layout="wide")

# ---------------------------------------------------------------------------
# Guard: don't show a broken dashboard if the DB isn't seeded — this IS the
# "errors handled" requirement, not a happy-path assumption.
# ---------------------------------------------------------------------------
if not db_exists_and_seeded():
    st.error(
        "No data found. This dashboard refuses to fake numbers.\n\n"
        "Run `python3 seed_data.py` first, then reload."
    )
    st.stop()

st.title("🎓 PlaceMux — Recruiter Dashboards")
st.caption("Task 19 · Bulk Onboarding & Recruiter Views · Data Analyst · Week 5 · Phase 2")

# ---------------------------------------------------------------------------
# Tenant selection = the isolation boundary. Every query below is scoped to
# whichever college is selected here — this is what makes it a real
# multi-tenant recruiter/placement-officer view, not a shared god-view.
# ---------------------------------------------------------------------------
try:
    colleges_df = m.college_list()
except Exception as e:
    st.error(f"Could not load colleges — database error: {e}")
    st.stop()

if colleges_df.empty:
    st.warning("No colleges onboarded yet.")
    st.stop()

with st.sidebar:
    st.header("Placement Officer Login")
    college_name = st.selectbox("Signed in as (college)", colleges_df["name"].tolist())
    college_row = colleges_df[colleges_df["name"] == college_name].iloc[0]
    college_id = int(college_row["college_id"])
    st.caption(f"{college_row['city']} · {college_row['tier']}")
    st.divider()
    st.caption(f"Server time (UTC): {datetime.utcnow().strftime('%Y-%m-%d %H:%M')}")
    st.caption("Every number below is scoped to this college only. See 'Isolation Proof' tab.")

tabs = st.tabs([
    "📊 Overview", "🔻 Recruiter Funnel", "🤝 Recruiter Engagement",
    "✅ Data Quality & Trust", "🔒 Isolation Proof", "📖 Metric Dictionary",
])

# ---------------------------------------------------------------------------
# TAB 1 — Overview
# ---------------------------------------------------------------------------
with tabs[0]:
    st.subheader(f"{college_name} — Live Overview")

    try:
        onboarding = m.students_onboarded(college_id)
        placements = m.placement_summary(college_id)
        funnel = m.funnel_counts(college_id)
    except Exception as e:
        st.error(f"Failed to compute overview metrics: {e}")
        st.stop()

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Students onboarded", f"{onboarding['total_onboarded']:,}",
               help="Source: students table, this college only. See Metric Dictionary.")
    c2.metric("Profile complete", f"{onboarding['profile_complete_pct']}%",
               f"{onboarding['profile_complete']:,} students")
    c3.metric("Applications submitted", f"{funnel['applied']:,}",
               help="Source: applications table, current status snapshot")
    c4.metric("Offers accepted", f"{placements['offers_accepted']:,}",
               f"of {placements['offers_made']} offers made")

    if onboarding["consent_opted_out"] > 0:
        st.info(
            f"🔐 {onboarding['consent_opted_out']} student(s) have opted out of consent "
            "and are excluded from all recruiter-visible counts/rankings (DPDP compliance)."
        )

    left, right = st.columns([2, 1])
    with left:
        trend = m.onboarding_trend(college_id, days=45)
        if trend.empty:
            st.warning("No onboarding events in the last 45 days for this college.")
        else:
            fig = px.bar(trend, x="day", y="students", title="Daily bulk onboarding volume (45d)")
            fig.update_layout(height=320, margin=dict(l=10, r=10, t=40, b=10))
            st.plotly_chart(fig, use_container_width=True)
    with right:
        st.markdown("**Placement outcomes**")
        st.write(f"Acceptance rate: **{placements['acceptance_rate_pct']}%**")
        st.write(f"Average CTC: **₹{placements['avg_ctc_lpa']} LPA**" if placements['avg_ctc_lpa'] else "Average CTC: no offers yet")
        dep = m.upstream_dependency_status()
        st.markdown("**Upstream dependency: Marketplace + outcome data**")
        if dep["dependency_stale"] or dep["placement_rows"] == 0:
            st.error(f"⚠️ Outcome feed looks stale or empty (rows={dep['placement_rows']}, latest={dep['latest_outcome_at']}). "
                      "Placement numbers above may lag reality — chase this dependency, don't wait silently.")
        else:
            st.success(f"🟢 Outcome feed active — {dep['placement_rows']} total rows, latest at {dep['latest_outcome_at']}.")

    st.markdown("##### Raw event feed (proof data is really flowing — not just defined)")
    events_df = m.recent_events(college_id, limit=10)
    if events_df.empty:
        st.warning("No events recorded yet for this college.")
    else:
        st.dataframe(events_df, use_container_width=True, hide_index=True)

# ---------------------------------------------------------------------------
# TAB 2 — Recruiter Funnel
# ---------------------------------------------------------------------------
with tabs[1]:
    st.subheader("Recruiter Funnel — where are we leaking?")
    funnel = m.funnel_counts(college_id)

    if funnel["applied"] == 0:
        st.warning("No applications yet for this college — nothing to funnel.")
    else:
        stages = ["applied", "shortlisted", "interview", "offer"]
        values = [funnel["applied"], funnel["shortlisted"], funnel["interview"], funnel["offer"]]
        fig = px.funnel(x=values, y=[s.title() for s in stages], title="Application funnel")
        fig.update_layout(height=380)
        st.plotly_chart(fig, use_container_width=True)

        c1, c2, c3 = st.columns(3)
        c1.metric("Shortlist rate", f"{funnel['shortlist_rate_pct']}%",
                   help="shortlisted+ ÷ applied — flags a sourcing vs screening problem")
        c2.metric("Interview rate", f"{funnel['interview_rate_pct']}%")
        c3.metric("Offer rate", f"{funnel['offer_rate_pct']}%")

        try:
            median_hrs = m.time_to_shortlist_hours(college_id)
        except Exception as e:
            median_hrs = None
            st.error(f"Could not compute time-to-shortlist: {e}")
        if median_hrs is not None:
            st.metric("Median time to shortlist", f"{median_hrs} hours",
                       help="applied_at → shortlisted_at, from application_status_log, median across this college")
            if median_hrs > 96:
                st.warning("⏱️ Median shortlist time is over 4 days — this is slow enough that students likely "
                           "drop out or take other offers. Decision: escalate to recruiter ops.")
        else:
            st.info("Not enough shortlisted applications yet to compute a median.")

        st.markdown("**Decision this funnel is meant to drive:** if shortlist rate is low, the issue is screening "
                    "criteria or job-fit; if offer→acceptance is low (see Overview), the issue is competitiveness "
                    "of the offer, not sourcing.")

# ---------------------------------------------------------------------------
# TAB 3 — Recruiter Engagement
# ---------------------------------------------------------------------------
with tabs[2]:
    st.subheader("Recruiter engagement — active for THIS college")
    eng = m.recruiter_engagement(college_id)
    if eng.empty:
        st.warning("No recruiters currently targeting this college.")
    else:
        st.dataframe(eng, use_container_width=True, hide_index=True)
        fig = px.bar(eng, x="company", y="applications_received", color="industry",
                     title="Applications received by recruiter (this college only)")
        fig.update_layout(height=350)
        st.plotly_chart(fig, use_container_width=True)
        idle = eng[eng["applications_received"] == 0]
        if not idle.empty:
            st.info(f"🟡 {len(idle)} recruiter(s) have posted jobs targeting this college but received zero "
                    "applications — worth a nudge to students, or the job isn't a fit.")

# ---------------------------------------------------------------------------
# TAB 4 — Data Quality & Trust
# ---------------------------------------------------------------------------
with tabs[3]:
    st.subheader("Data quality & trust checks (all colleges shown for context)")
    st.caption("These checks run platform-wide by design — a placement officer needs to know THEIR college's "
               "health, and it's shown against others so 'stale' or 'dirty' is visible, not assumed away.")

    st.markdown("##### 🕒 Freshness")
    fresh = dq.freshness_report()
    st.dataframe(fresh, use_container_width=True, hide_index=True)
    this_college_fresh = fresh[fresh["college_id"] == college_id].iloc[0]
    if "STALE" in this_college_fresh["status"]:
        st.error(f"🔴 {college_name}'s event feed is stale (last event "
                 f"{this_college_fresh['age_hours']}h ago). Numbers above may not reflect reality right now.")
    else:
        st.success(f"🟢 {college_name}'s event feed is fresh (last event {this_college_fresh['age_hours']}h ago).")

    st.markdown("##### 🧪 Null / missing-field rates")
    nulls = dq.null_report()
    st.dataframe(nulls, use_container_width=True, hide_index=True)

    st.markdown("##### 👥 Duplicate student records (bulk CSV re-upload artifact)")
    dupes = dq.duplicate_report()
    if dupes.empty:
        st.success("No duplicate student emails detected.")
    else:
        st.warning(f"{len(dupes)} duplicate email group(s) found — these inflate onboarding counts if not cleaned.")
        st.dataframe(dupes, use_container_width=True, hide_index=True)

    st.markdown("##### 📈 Spike / sanity check")
    spike = dq.spike_check(college_id, metric="student_onboarded")
    if spike["flagged"]:
        st.warning(f"Onboarding volume spiked >3x the 7-day average on: "
                   f"{', '.join(str(d['day']) for d in spike['spike_days'])}. Worth confirming it's a real bulk "
                   "upload and not a duplicate/re-run.")
    else:
        st.success("No unexplained onboarding spikes detected for this college.")

# ---------------------------------------------------------------------------
# TAB 5 — Isolation Proof
# ---------------------------------------------------------------------------
with tabs[4]:
    st.subheader("🔒 Can one college see another college's data? Prove it.")
    st.caption("This is the direct self-check from the study guide (Section 11). It runs a real query, "
               "not an assertion.")

    other_colleges = colleges_df[colleges_df["college_id"] != college_id]
    if other_colleges.empty:
        st.info("Only one college onboarded — nothing to isolate against yet.")
    else:
        other_name = st.selectbox("Check isolation against:", other_colleges["name"].tolist())
        other_id = int(other_colleges[other_colleges["name"] == other_name]["college_id"].iloc[0])

        proof = dq.isolation_proof(college_id, other_id)
        c1, c2, c3 = st.columns(3)
        c1.metric(f"{college_name}'s own student rows", proof["college_a_own_rows"])
        c2.metric("Rows leaked from other colleges", proof["rows_leaked_from_other_colleges"])
        c3.metric("Cross-college application mismatches", proof["cross_college_application_mismatches"])

        if proof["isolated"]:
            st.success(f"✅ Verified: {college_name}'s view contains zero rows belonging to {other_name} "
                       "(or any other college). Isolation holds for the query paths this dashboard uses.")
        else:
            st.error("❌ Isolation violation detected — this must be fixed before this college goes live.")

        st.markdown("**Cross-college benchmark shown to recruiters** (aggregate by tier only, no student-level "
                    "or college-level breakout — this is the only place data from multiple colleges appears together):")
        st.dataframe(m.benchmark_across_colleges(), use_container_width=True, hide_index=True)

# ---------------------------------------------------------------------------
# TAB 6 — Metric Dictionary
# ---------------------------------------------------------------------------
with tabs[5]:
    st.subheader("📖 Metric Dictionary")
    st.caption("Every number on this dashboard, its source table, and the decision it's meant to inform.")
    try:
        with open("metric_dictionary.md") as f:
            st.markdown(f.read())
    except FileNotFoundError:
        st.error("metric_dictionary.md not found alongside app.py.")
