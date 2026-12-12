"""
Query any metric from metrics/kpi_tree.yml with safe, parameterised filters.
Used by the notebooks, the Streamlit app, the monitors and the AI agent, so a metric
can only ever mean one thing.

    python metrics/query.py --list
    python metrics/query.py payment_success_rate --group-by partner_route --start 2025-06-01 --end 2025-06-30
"""
from pathlib import Path
import argparse
import datetime as dt
import duckdb
import yaml

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "warehouse.duckdb"
METRICS = yaml.safe_load((ROOT / "metrics" / "kpi_tree.yml").read_text())["metrics"]

# Columns a caller may group or filter by, per source table. Anything else is rejected,
# which is what stops an agent (or a typo) from injecting SQL.
DIMENSIONS = {
    "fct_ops_daily": {"day", "team", "week", "month"},
    "fct_daily_payments": {"day", "corridor", "partner_route", "payment_method", "week", "month"},
}
TIME_GRAINS = {"week": "date_trunc('week', day)", "month": "date_trunc('month', day)"}


def query_metric(metric, start=None, end=None, group_by=None, filters=None, con=None):
    if metric not in METRICS:
        raise ValueError(f"Unknown metric '{metric}'. Known: {sorted(METRICS)}")
    m = METRICS[metric]
    src = m["source"]
    group_by = group_by or []
    filters = filters or {}
    for col in list(group_by) + list(filters):
        if col not in DIMENSIONS[src]:
            raise ValueError(f"'{col}' is not a dimension of {metric}. Allowed: {sorted(DIMENSIONS[src])}")
    select_dims = [f"{TIME_GRAINS.get(g, g)} as {g}" for g in group_by]
    where, params = [], []
    if start:
        where.append("day >= ?"); params.append(dt.date.fromisoformat(str(start)))
    if end:
        where.append("day <= ?"); params.append(dt.date.fromisoformat(str(end)))
    for col, val in filters.items():
        where.append(f"{col} = ?"); params.append(val)
    sql = f"select {', '.join(select_dims + [m['sql'] + ' as value'])} from {src}"
    if where:
        sql += " where " + " and ".join(where)
    if group_by:
        sql += f" group by {', '.join(str(i + 1) for i in range(len(group_by)))} order by 1"
    own = con is None
    con = con or duckdb.connect(str(DB), read_only=True)
    try:
        return con.execute(sql, params).df()
    finally:
        if own:
            con.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("metric", nargs="?")
    ap.add_argument("--group-by", nargs="*", default=[])
    ap.add_argument("--start"); ap.add_argument("--end")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list or not a.metric:
        for k, v in METRICS.items():
            print(f"{k:<22} parent={str(v.get('parent')):<20} {v['definition']}")
    else:
        print(METRICS[a.metric]["definition"], "\n")
        print(query_metric(a.metric, a.start, a.end, a.group_by).to_string(index=False))
