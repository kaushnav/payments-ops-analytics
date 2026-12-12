"""
Read-only tools an AI agent can call. They are plain Python functions, so they can be served over MCP
(agent/mcp_server.py), called from the Claude API (agent/ask.py), and unit-tested (tests_py/).

Safety by design:
* No free-form SQL. Metrics, dimensions and filters are checked against metrics/kpi_tree.yml and an allow-list;
  values are passed as query parameters.
* Read-only connection to the warehouse.
* Every call is logged (time, tool, inputs, rows returned, latency, error) to data/agent_log.duckdb,
  so agent usage can be monitored like any other system.
"""
from pathlib import Path
import functools
import json
import sys
import time
import datetime as dt
import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from metrics.query import METRICS, DIMENSIONS, query_metric

LOG_DB = ROOT / "data" / "agent_log.duckdb"
MAX_ROWS = 200


def _log(tool, args, rows, latency_ms, error):
    con = duckdb.connect(str(LOG_DB))
    con.execute("""create table if not exists agent_calls (
        called_at timestamp, tool varchar, args json, rows_returned integer, latency_ms double, error varchar)""")
    con.execute("insert into agent_calls values (?, ?, ?, ?, ?, ?)",
                [dt.datetime.now(), tool, json.dumps(args, default=str), rows, latency_ms, error])
    con.close()


def logged(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        t0 = time.perf_counter()
        try:
            out = fn(*args, **kwargs)
            rows = len(out.get("rows", [])) if isinstance(out, dict) else None
            _log(fn.__name__, kwargs or list(args), rows, (time.perf_counter() - t0) * 1000, None)
            return out
        except Exception as e:
            _log(fn.__name__, kwargs or list(args), 0, (time.perf_counter() - t0) * 1000, str(e))
            raise
    return wrapper


def _records(df):
    df = df.head(MAX_ROWS).copy()
    for c in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[c]):
            df[c] = df[c].dt.date.astype(str)
    return json.loads(df.to_json(orient="records", date_format="iso"))


@logged
def list_metrics():
    """List every metric with its definition, unit, parent in the KPI tree and allowed dimensions."""
    return {"rows": [dict(metric=k, label=v["label"], definition=v["definition"], unit=v["unit"],
                          parent=v.get("parent"), dimensions=sorted(DIMENSIONS[v["source"]]))
                     for k, v in METRICS.items()]}


@logged
def get_metric(metric: str, start_date: str, end_date: str, group_by: list[str] | None = None,
               filters: dict | None = None):
    """Compute a metric between two dates (inclusive), optionally grouped by allowed dimensions
    (e.g. ["partner_route"] or ["month", "team"]) and filtered (e.g. {"team": "kyc"})."""
    df = query_metric(metric, start_date, end_date, group_by or [], filters or {})
    m = METRICS[metric]
    return {"metric": metric, "definition": m["definition"], "unit": m["unit"],
            "period": [start_date, end_date], "rows": _records(df)}


@logged
def explain_metric(metric: str):
    """Definition, formula, caveats, parent and children of a metric in the KPI tree."""
    if metric not in METRICS:
        raise ValueError(f"Unknown metric '{metric}'")
    m = METRICS[metric]
    children = [k for k, v in METRICS.items() if v.get("parent") == metric]
    return {"metric": metric, **{k: m.get(k) for k in ("label", "definition", "sql", "unit", "caveats", "parent")},
            "children": children, "rows": []}


@logged
def get_alerts(start_date: str, end_date: str, monitor: str | None = None):
    """Monitoring alerts between two dates. monitor: payment_failure_spike, ops_overload or data_freshness."""
    path = ROOT / "data" / "monitoring_alerts.parquet"
    df = pd.read_parquet(path)
    df = df[(df.day.astype(str) >= start_date) & (df.day.astype(str) <= end_date)]
    if monitor:
        df = df[df.monitor == monitor]
    return {"rows": _records(df)}


@logged
def get_capacity_plan(team: str | None = None):
    """Weekly forecast cases and scheduled hours needed for Jan-Feb 2026, per team, vs the current method."""
    df = pd.read_csv(ROOT / "reports" / "capacity_plan_2026q1.csv", parse_dates=["day"])
    if team:
        df = df[df.team == team]
    df["week"] = df.day.dt.to_period("W").dt.start_time
    w = df.groupby(["team", "week"], as_index=False)[["forecast_cases", "hours_needed", "hours_current_method"]].sum()
    return {"rows": _records(w.round(1))}


TOOLS = [list_metrics, get_metric, explain_metric, get_alerts, get_capacity_plan]
