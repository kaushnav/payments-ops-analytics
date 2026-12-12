"""
Operations and payments control room.     streamlit run app/streamlit_app.py
Every number comes from metrics/kpi_tree.yml through the same query layer the agent uses.
"""
from pathlib import Path
import os
import sys
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from metrics.query import query_metric, METRICS
from agent import tools

st.set_page_config(page_title="Payments & Ops control room", layout="wide")
st.title("Payments & operations control room")
st.caption("Synthetic data, Jan 2024 – Dec 2025. Definitions: metrics/kpi_tree.yml")

c1, c2 = st.columns(2)
start = c1.date_input("From", pd.Timestamp("2025-10-01"), min_value=pd.Timestamp("2024-01-01"), max_value=pd.Timestamp("2025-12-31"))
end = c2.date_input("To", pd.Timestamp("2025-12-31"), min_value=pd.Timestamp("2024-01-01"), max_value=pd.Timestamp("2025-12-31"))
s, e = str(start), str(end)


def kpi(col, metric, fmt):
    v = query_metric(metric, s, e).value.iloc[0]
    col.metric(METRICS[metric]["label"], fmt(v), help=METRICS[metric]["definition"])


ops_tab, pay_tab, alert_tab, ask_tab = st.tabs(["Operations", "Payments", "Alerts", "Ask the data"])

with ops_tab:
    k = st.columns(4)
    kpi(k[0], "sla_attainment", lambda v: f"{v:.1%}")
    kpi(k[1], "utilisation", lambda v: f"{v:.2f}")
    kpi(k[2], "cases_created", lambda v: f"{v:,.0f}")
    kpi(k[3], "avg_handling_minutes", lambda v: f"{v:.1f} min")
    st.subheader("Weekly utilisation by team (target 0.80, risk above 0.85)")
    u = query_metric("utilisation", s, e, ["week", "team"]).pivot(index="week", columns="team", values="value")
    st.line_chart(u)
    st.subheader("Weekly SLA attainment by team")
    st.line_chart(query_metric("sla_attainment", s, e, ["week", "team"]).pivot(index="week", columns="team", values="value"))
    st.subheader("Capacity plan, Jan–Feb 2026 (forecast vs current method)")
    plan = pd.DataFrame(tools.get_capacity_plan()["rows"])
    team = st.selectbox("Team", sorted(plan.team.unique()))
    st.bar_chart(plan[plan.team == team].set_index("week")[["hours_needed", "hours_current_method"]], stack=False)

with pay_tab:
    k = st.columns(4)
    kpi(k[0], "payment_success_rate", lambda v: f"{v:.2%}")
    kpi(k[1], "transfers", lambda v: f"{v:,.0f}")
    kpi(k[2], "revenue_eur", lambda v: f"€{v:,.0f}")
    kpi(k[3], "avg_delivery_hours", lambda v: f"{v:.1f} h")
    dim = st.radio("Split failure rate by", ["partner_route", "payment_method", "corridor"], horizontal=True)
    st.line_chart(query_metric("payment_failure_rate", s, e, ["day", dim]).pivot(index="day", columns=dim, values="value"))

with alert_tab:
    a = pd.DataFrame(tools.get_alerts(s, e)["rows"])
    st.write(f"{len(a)} alerts in the period")
    if len(a):
        st.dataframe(a, hide_index=True, use_container_width=True)

with ask_tab:
    st.write("Ask a question. The agent can only use read-only, tested metric tools, and shows which ones it called.")
    q = st.text_input("Question", "Which partner route had the higher failure rate in June 2025?")
    if not os.getenv("ANTHROPIC_API_KEY") and not (ROOT / ".env").exists():
        st.info("Set ANTHROPIC_API_KEY (or create .env from .env.example) to enable this tab.")
    elif st.button("Ask"):
        from agent.ask import ask
        with st.spinner("Thinking..."):
            r = ask(q)
        st.markdown(r["answer"])
        st.caption("Tools called: " + ", ".join(t["tool"] for t in r["trace"]))
